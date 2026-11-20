"""Step 12: yearly outlook 2026 to the horizon year, 2030 (expected odds for each coming year).

Rain in one given year cannot be predicted years ahead (it depends on a few storms). What can
be forecast is how the odds shift as the climate changes. For each year Y:
  factor[Y, month] = monthly rain change interpolated linearly between the centres of the
                     CMIP6 windows (hist 1995-2014 -> near 2021-2040 -> future 2041-2060),
  rain_Y = observed daily rain 1991-2025 × factor[Y, month]   (delta method),
  water model on rain_Y -> P50, P80, chance the need is met, years out of 10 for year Y.
Median over models = main line; each model separately (every `band_every` years) = spread band.

Out: data/processed/outlook_yearly.csv (jessr_id, scenario, year, ...),
     outputs/outlook_zone.csv, outputs/charts/outlook_zone.(png|html), hero_outlook.(png|html)
"""
from __future__ import annotations

import argparse
import json

import geopandas as gpd
import numpy as np
import pandas as pd

from common import (CHARTS, INTERIM, OUTPUTS, PROCESSED, decision, load_config, load_module,
                    load_rain, qc_report)


def centres(cfg) -> dict[str, float]:
    c = cfg["cmip6"]
    return {p: (c[p][0] + c[p][1]) / 2 for p in ("hist", "near", "future") if p in c}


def year_factor(year: float, ratios: dict[str, np.ndarray], cen: dict[str, float]) -> np.ndarray:
    """12 monthly factors for `year`, piecewise-linear through (hist, 1), (near, r), (future, r)."""
    pts = sorted([(cen["hist"], np.ones(12))] + [(cen[p], ratios[p]) for p in ("near", "future") if p in ratios])
    xs = [x for x, _ in pts]
    if year <= xs[0]:
        return pts[0][1]
    for (x0, f0), (x1, f1) in zip(pts[:-1], pts[1:]):
        if year <= x1:
            return f0 + (f1 - f0) * (year - x0) / (x1 - x0)
    (x0, f0), (x1, f1) = pts[-2], pts[-1]          # beyond the last centre: extend the last segment
    return f1 + (f1 - f0) * (year - x1) / (x1 - x0)


def ratio_table(cm: pd.DataFrame, cl, scenario: str, model: str | None,
                weights: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """Monthly factors per window: ensemble (annual-consistent median, see step 8) or one model."""
    out = {}
    for per in ("near", "future"):
        if per not in cm["period"].unique():
            continue
        if model is None:
            d = cl.deltas(cm, per, weights)
            r = d[d["scenario"] == scenario].set_index("month")["delta"]
        else:
            r = cl.model_ratios(cm, per)
            r = r[(r["scenario"] == scenario) & (r["model"] == model)].set_index("month")["ratio"]
        if len(r) == 12:
            out[per] = r.sort_index().to_numpy()
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    args = ap.parse_args()
    cfg = load_config(args.config)
    oc = cfg["outlook"]
    wm, cl = load_module("04_water_model"), load_module("08_climate_2050")
    cm = pd.read_csv(PROCESSED / "cmip6_monthly.csv")
    rain, smap = load_rain()
    cat = pd.DataFrame(gpd.read_file(INTERIM / "catchments.geojson").drop(columns="geometry"))
    area = cat.set_index("jessr_id")["catchment_area_m2"]
    month = pd.to_datetime(rain["date"]).dt.month.to_numpy() - 1
    base = rain["rain_mm"].to_numpy()
    cen = centres(cfg)
    years = list(range(oc["years"][0], oc["years"][1] + 1))
    if "near" not in cm["period"].unique():
        decision("Outlook: no near-term CMIP6 window, years interpolated between 1995-2014 and 2041-2060 only.")
    decision("Yearly outlook = expected odds for each year (delta method with the CMIP6 change interpolated "
             "linearly between window centres), not a prediction of that year's actual rain. Baseline rain "
             "1991-2025 is taken as the 1995-2014 reference climate.")

    def run_with(f12):
        r = rain.copy()
        r["rain_mm"] = base * f12[month]
        return wm.run(r, cat, cfg, 0, smap)

    rows, zone, band = [], [], []
    for sc in cfg["cmip6"]["scenarios"]:
        med = ratio_table(cm, cl, sc, None, cl.month_weights(rain))
        if not med:
            continue
        for y in years:
            f = year_factor(y, med, cen)
            o = run_with(f)
            o["scenario"], o["year"] = sc, y
            rows.append(o[["jessr_id", "scenario", "year", "runoff_p50_m3", "runoff_p80_m3",
                           "reliability_pct", "years_out_of_10"]])
            zone.append({"scenario": sc, "year": y, "rain_change_pct": 100 * (np.average(f, weights=np.bincount(
                month, weights=base, minlength=12)) - 1),
                "median_years_out_of_10": float(o["reliability_pct"].median() / 10),
                "share_reliable_pct": 100 * float((o["reliability_pct"] >= cfg["decision"]["reliability_ok_pct"]).mean()),
                "median_p80_m3": float(o["runoff_p80_m3"].median())})
        for y in years[::oc["band_every"]] + ([years[-1]] if (len(years) - 1) % oc["band_every"] else []):
            for model in sorted(cm["model"].unique()):
                rt = ratio_table(cm, cl, sc, model)
                if not rt:
                    continue
                o = run_with(year_factor(y, rt, cen))
                band.append({"scenario": sc, "year": y, "model": model,
                             "share_reliable_pct": 100 * float(
                                 (o["reliability_pct"] >= cfg["decision"]["reliability_ok_pct"]).mean())})
    out = pd.concat(rows, ignore_index=True)
    out[["runoff_p50_m3", "runoff_p80_m3"]] = out[["runoff_p50_m3", "runoff_p80_m3"]].round(0)
    out["reliability_pct"] = out["reliability_pct"].round(1)
    out.to_csv(PROCESSED / "outlook_yearly.csv", index=False)
    z = pd.DataFrame(zone)
    b = pd.DataFrame(band)
    if not b.empty:
        bb = b.groupby(["scenario", "year"])["share_reliable_pct"].agg(["min", "max"]).reset_index()
        z = z.merge(bb.rename(columns={"min": "models_min_share_pct", "max": "models_max_share_pct"}),
                    on=["scenario", "year"], how="left")
    z = z.round(2)
    z.to_csv(OUTPUTS / "outlook_zone.csv", index=False)
    charts(cfg, z, out)
    # the map layer is assembled in step 14 (export_map + ML + decision + finance)
    main_sc = cfg["cmip6"]["main_scenario"]
    zm = z[z["scenario"] == main_sc].set_index("year")
    pick = list(zm.index)
    qc_report("12_yearly_outlook", out, ["year", "runoff_p80_m3", "reliability_pct", "years_out_of_10"],
              [f"{main_sc} zone outlook (median jessr):\n" +
               zm.loc[pick, ["rain_change_pct", "median_years_out_of_10", "share_reliable_pct"]
                      + [c for c in zm.columns if c.startswith("models_")]].to_string()])


def trend_word(a: float, b: float, tol: float = 0.5) -> str:
    """Plain trend between two 'years out of 10' values."""
    if not (np.isfinite(a) and np.isfinite(b)):
        return None
    return "improving" if b - a > tol else "declining" if a - b > tol else "stable"


def export_map(cfg, out: pd.DataFrame):
    """outputs/jessour_forecast.geojson: one Point per jessr with the future signals as columns."""
    oc = cfg["outlook"]
    nd = load_module("06_ndvi")
    pts = gpd.read_file(INTERIM / "jessour_points.geojson")[["jessr_id", "lon", "lat", "confidence", "geometry"]]
    main = cfg["cmip6"]["main_scenario"]
    yrs = [y for y in oc["map_years"] if y in set(out["year"])]
    wide = pts.copy()
    for sc in sorted(out["scenario"].unique()):
        o = out[(out["scenario"] == sc) & out["year"].isin(yrs)]
        suf = "" if sc == main else f"_{sc}"
        for col, name in (("years_out_of_10", "years_out_of_10"), ("reliability_pct", "reliability_pct"),
                          ("runoff_p80_m3", "runoff_p80_m3"), ("runoff_p50_m3", "runoff_p50_m3")):
            if sc != main and col in ("runoff_p50_m3",):
                continue
            pv = o.pivot(index="jessr_id", columns="year", values=col)
            for y in yrs:
                wide[f"{name}_{y}{suf}"] = wide["jessr_id"].map(pv[y])
        first, last = yrs[0], yrs[-1]
        wide[f"water_trend_{first}_{last}{suf}"] = [
            trend_word(a, b) for a, b in zip(wide[f"years_out_of_10_{first}{suf}"], wide[f"years_out_of_10_{last}{suf}"])]
    # vegetation condition projected by extending each terrace's own 2018-2026 trend
    ns = PROCESSED / "ndvi_signals.csv"
    if ns.exists():
        sig = pd.read_csv(ns).set_index("jessr_id")
        wide["condition_2026"] = wide["jessr_id"].map(sig["condition"])
        for y in oc["condition_years"]:
            dy = y - oc["ndvi_ref_year"]
            c = sig["ndvi_contrast"] + sig["contrast_trend"] * dy
            wide[f"condition_{y}"] = wide["jessr_id"].map(pd.Series(
                [nd.classify(ci, ti, cfg["ndvi"]["condition"]) for ci, ti in zip(c, sig["ndvi_trend"])],
                index=sig.index))
        decision(f"Projected condition {oc['condition_years']} = today's NDVI contrast extended with each "
                 "terrace's own 2018-2026 contrast trend (linear, 9 years of data): indicative only.")
    for c in wide.columns:
        if c.startswith(("runoff_",)):
            wide[c] = wide[c].round(0)
        elif c.startswith("reliability_"):
            wide[c] = wide[c].round(1)
    wide = wide.astype({c: "Int64" for c in wide.columns if c.startswith("years_out_of_10_")})
    wide.to_crs("EPSG:4326").to_file(OUTPUTS / "jessour_forecast.geojson", driver="GeoJSON")
    decision("Future signals per jessr for the map are in outputs/jessour_forecast.geojson (separate file so "
             "jessour_scored.geojson keeps exactly the contract columns).")


def charts(cfg, z: pd.DataFrame, out: pd.DataFrame):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import plotly.graph_objects as go

    cols = {"ssp245": "#e67e22", "ssp585": "#c0392b"}
    names = {"ssp245": "SSP2-4.5 (middle road)", "ssp585": "SSP5-8.5 (high emissions)"}
    ok = cfg["decision"]["reliability_ok_pct"]
    f, ax = plt.subplots(figsize=(8, 4))
    g = go.Figure()
    for sc, d in z.groupby("scenario"):
        ax.plot(d["year"], d["share_reliable_pct"], color=cols.get(sc), lw=2, label=names.get(sc, sc))
        g.add_trace(go.Scatter(x=d["year"], y=d["share_reliable_pct"], name=names.get(sc, sc),
                               line=dict(color=cols.get(sc))))
        if "models_min_share_pct" in d:
            dd = d.dropna(subset=["models_min_share_pct"])
            ax.fill_between(dd["year"], dd["models_min_share_pct"], dd["models_max_share_pct"],
                            color=cols.get(sc), alpha=0.15)
            g.add_trace(go.Scatter(x=list(dd["year"]) + list(dd["year"][::-1]),
                                   y=list(dd["models_max_share_pct"]) + list(dd["models_min_share_pct"][::-1]),
                                   fill="toself", fillcolor=cols.get(sc), opacity=0.15, line=dict(width=0),
                                   name=f"{sc}: range of the 5 climate models", hoverinfo="skip"))
    ax.set(xlabel="year", ylabel="% of jessr", ylim=(0, 100),
           title=f"Jessr that meet their water need at least {ok / 10:.0f} years out of 10")
    ax.legend()
    f.tight_layout()
    f.savefig(CHARTS / "outlook_zone.png", dpi=150)
    plt.close(f)
    g.update_layout(template="plotly_white", yaxis_range=[0, 100], xaxis_title="year", yaxis_title="% of jessr",
                    title=f"Jessr that meet their water need at least {ok / 10:.0f} years out of 10")
    g.write_html(CHARTS / "outlook_zone.html", include_plotlyjs="cdn")

    hero_f = OUTPUTS / "hero.json"
    if not hero_f.exists():
        return
    jid = json.loads(hero_f.read_text())["jessr_id"]
    h = out[out["jessr_id"] == jid]
    f, ax = plt.subplots(figsize=(8, 4))
    g = go.Figure()
    for sc, d in h.groupby("scenario"):
        ax.plot(d["year"], d["reliability_pct"] / 10, color=cols.get(sc), lw=2, label=names.get(sc, sc))
        g.add_trace(go.Scatter(x=d["year"], y=d["reliability_pct"] / 10, name=names.get(sc, sc),
                               line=dict(color=cols.get(sc))))
    ax.set(xlabel="year", ylabel="years out of 10 the need is met", ylim=(0, 10.2), title=f"{jid}: outlook")
    ax.legend()
    f.tight_layout()
    f.savefig(CHARTS / "hero_outlook.png", dpi=150)
    plt.close(f)
    g.update_layout(template="plotly_white", title=f"{jid}: years out of 10 the need is met",
                    yaxis_range=[0, 10.2])
    g.write_html(CHARTS / "hero_outlook.html", include_plotlyjs="cdn")


if __name__ == "__main__":
    main()
