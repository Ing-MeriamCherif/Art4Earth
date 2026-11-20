"""Step 11_gain: yearly gain, value over time and loan capacity per jessr.

Steps 2-5 run twice (P80 = safe year, P50 = normal year):
  1 terrace_area    terrace_area_m2 if given, else dike_length_m × terrace_depth_m
  2 water_in        runoff + rain on the terrace
  3 usable          min(water_in, need); limit = "water" if water_in < need else "terrace"
  4 olives, oil     usable × water productivity, × oil yield
  5 gross, net      oil × price; net = gross × (1 − harvest cost share) − maintenance
  6 npv, payback    P80 net × replanting ramp (restore / rebuild), discounted over the lifetime, minus cost
  7 Monte Carlo     P50 case with runoff, water productivity, oil yield and price sampled: P10 / P50 / P90
  8 Enda / funders  max loan from P80 net, cost per m³ of water over the lifetime
  9 gain_sentence
Costs come from cost_model.economics(). Every parameter is in config.yaml `gain`.

Out: outputs/economics.csv, gain columns merged into outputs/jessour_scored.geojson, outputs/top10.csv,
     charts for the top-1 jessr (waterfall, cumulative cash flow, Monte Carlo histogram).
"""
from __future__ import annotations

import argparse
import json

import geopandas as gpd
import numpy as np
import pandas as pd

from common import CHARTS, INTERIM, OUTPUTS, decision, load_config, qc_report, resolve
from cost_model import economics

OUT_COLS = ["terrace_area_m2", "terrace_need_m3", "usable_water_p80_m3", "limit", "oil_kg_p80",
            "gain_gross_p80_tnd", "gain_net_p80_tnd", "gain_net_p50_tnd", "gain_p10_tnd", "gain_p50_tnd",
            "gain_p90_tnd", "npv_tnd", "payback_year", "cost_per_m3_tnd", "max_loan_tnd", "gain_sentence"]
WORKS = {"repair_now", "restore", "rebuild"}


# ---------------------------------------------------------------- steps (scalars or numpy arrays)
def terrace_area(dike_length_m, terrace_depth_m, terrace_area_m2=None):
    """Step 1."""
    est = np.asarray(dike_length_m, float) * terrace_depth_m
    if terrace_area_m2 is None:
        return est
    given = np.asarray(terrace_area_m2, float)
    return np.where(np.isfinite(given), given, est)


def water_in(runoff, rain_mm, area):
    """Step 2: runoff from the catchment + rain falling on the terrace itself (m³)."""
    return runoff + rain_mm / 1000 * area


def usable_water(w_in, area, crop_need_mm):
    """Step 3: need, usable water and what limits the yield."""
    need = area * crop_need_mm / 1000
    usable = np.minimum(w_in, need)
    limit = np.where(w_in < need, "water", "terrace")
    return need, usable, limit


def oil(usable, water_productivity_kg_m3, oil_yield):
    """Step 4."""
    olives = usable * water_productivity_kg_m3
    return olives, olives * oil_yield


def money(oil_kg, oil_price_tnd_kg, harvest_cost_share, maintenance_tnd_year):
    """Step 5."""
    gross = oil_kg * oil_price_tnd_kg
    return gross, gross * (1 - harvest_cost_share) - maintenance_tnd_year


def chain(runoff, rain_mm, area, maintenance, g, wp=None, oy=None, price=None):
    """Steps 2-5 for one runoff case."""
    wp = g["water_productivity_kg_m3"] if wp is None else wp
    oy = g["oil_yield"] if oy is None else oy
    price = g["oil_price_tnd_kg"] if price is None else price
    need, usable, limit = usable_water(water_in(runoff, rain_mm, area), area, g["crop_need_mm"])
    olives, oil_kg = oil(usable, wp, oy)
    gross, net = money(oil_kg, price, g["harvest_cost_share"], maintenance)
    return {"need": need, "usable": usable, "limit": limit, "oil_kg": oil_kg, "gross": gross, "net": net}


def ramp_for(action: str, g: dict) -> np.ndarray:
    """Step 6: production ramp (replanted trees for restore / rebuild)."""
    n = g["lifetime_years"]
    r = (list(g["replant_ramp"]) + [1.0] * n) if action in ("restore", "rebuild") else [1.0] * n
    return np.array(r[:n], float)


def value_over_time(net_p80, cost, action, g):
    """Step 6: NPV and payback year (first year the cumulative discounted gain covers the cost)."""
    ramp = ramp_for(action, g)
    t = np.arange(g["lifetime_years"])
    disc = net_p80 * ramp / (1 + g["discount_rate"]) ** (t + 1)
    cum = np.cumsum(disc)
    hit = np.nonzero(cum >= cost)[0]
    return float(disc.sum() - cost), (int(hit[0]) + 1 if len(hit) else None), cum


def monte_carlo(runoff_p50, rain_mm, area, maintenance, g):
    """Step 7: P10 / P50 / P90 of the P50-case net gain (vectorised: jessr × samples)."""
    rng = np.random.default_rng(42)
    n = g["mc_n"]
    u = lambda key: rng.uniform(*g[key], size=n)[None, :]  # noqa: E731
    scale, wp, oy, price = u("mc_runoff_scale"), u("mc_water_productivity"), u("mc_oil_yield"), u("mc_oil_price")
    res = chain(runoff_p50[:, None] * scale, rain_mm[:, None], area[:, None], maintenance[:, None], g,
                wp=wp, oy=oy, price=price)
    return np.percentile(res["net"], [10, 50, 90], axis=1), res["net"]


def funder_metrics(net_p80, usable_p80, cost, g):
    """Step 8."""
    max_loan = np.maximum(net_p80, 0) * g["repayment_share"] * g["loan_years"]
    denom = usable_p80 * g["lifetime_years"]
    with np.errstate(divide="ignore", invalid="ignore"):
        per_m3 = np.where(denom > 0, cost / denom, np.nan)
    return max_loan, per_m3


def sentence(cost, oil_kg_p80, net_p80, payback, p10, p90) -> str:
    """Step 9."""
    pb = f"{int(payback)}" if payback is not None and not pd.isna(payback) else "more than the lifetime of"
    return (f"Repair cost ~{cost:,.0f} TND. In a safe year this jessr gives {oil_kg_p80:,.0f} kg of olive oil, "
            f"about {net_p80:,.0f} TND/year net, and pays back in {pb} years. "
            f"Range: {p10:,.0f}–{p90:,.0f} TND/year.")


# ---------------------------------------------------------------- whole table
def load_inputs(cfg) -> pd.DataFrame:
    sc = gpd.read_file(OUTPUTS / "jessour_scored.geojson")
    pts = gpd.read_file(INTERIM / "jessour_points.geojson")[["jessr_id", "length_m", "tile_id"]]
    df = pd.DataFrame(sc.drop(columns="geometry")).merge(pd.DataFrame(pts), on="jessr_id", how="left")
    df["dike_length_m"] = df["length_m"]
    missing = df["dike_length_m"].isna()
    if missing.any():
        df.loc[missing, "dike_length_m"] = dike_length_from_boxes(cfg, df.loc[missing])
        df["dike_length_m"] = df["dike_length_m"].fillna(df["dike_length_m"].median())
    return df


def dike_length_from_boxes(cfg, rows: pd.DataFrame) -> pd.Series:
    """Long side of the YOLO box in pixels × tile pixel size (m), when length_m is missing."""
    try:
        det = gpd.read_file(resolve(cfg["points"]["yolo_detections"]))
        tiles = {f["properties"]["file"].split("/")[-1][:-4]: f["properties"]["pixel_size"]
                 for f in json.loads(resolve(cfg["points"]["tiles_index"]).read_text())["features"]}
        det["tid"] = det["tile"].str.split("/").str[-1].str[:-4]
        det["len"] = [max(b[2] - b[0], b[3] - b[1]) * tiles.get(t, np.nan)
                      for b, t in zip(det["box_px"], det["tid"])]
        from scipy.spatial import cKDTree
        tree = cKDTree(np.c_[det["lon"], det["lat"]])
        _, i = tree.query(np.c_[rows["lon"], rows["lat"]])
        return pd.Series(det["len"].to_numpy()[i], index=rows.index)
    except Exception:  # noqa: BLE001
        return pd.Series(np.nan, index=rows.index)


def compute(cfg: dict, df: pd.DataFrame) -> pd.DataFrame:
    """Every gain column for every jessr (used by the step and by the app)."""
    g = cfg["gain"]
    eco = economics(cfg, df.assign(terrace_area_m2=terrace_area(df["dike_length_m"], g["terrace_depth_m"],
                                                                 df.get("terrace_area_obs_m2"))))
    df = df.drop(columns=[c for c in eco.columns if c != "jessr_id" and c in df]).merge(eco, on="jessr_id")
    area = terrace_area(df["dike_length_m"], g["terrace_depth_m"], df.get("terrace_area_obs_m2"))
    rain = df["rain_mean_mm"].to_numpy(float)
    maint = df["maintenance_tnd_year"].to_numpy(float)
    cost = df["cost_estimate_tnd"].to_numpy(float)
    p80 = chain(df["runoff_p80_m3"].to_numpy(float), rain, area, maint, g)
    p50 = chain(df["runoff_p50_m3"].to_numpy(float), rain, area, maint, g)
    vals = [value_over_time(n, c, a, g) for n, c, a in zip(p80["net"], cost, df["recommended_action"])]
    (q10, q50, q90), _ = monte_carlo(df["runoff_p50_m3"].to_numpy(float), rain, area, maint, g)
    loan, per_m3 = funder_metrics(p80["net"], p80["usable"], cost, g)
    out = pd.DataFrame({
        "jessr_id": df["jessr_id"], "recommended_action": df["recommended_action"],
        "cost_method": df["cost_method"], "cost_estimate_tnd": cost.round(0),
        "maintenance_tnd_year": maint.round(0), "dike_length_m": df["dike_length_m"].round(1),
        "terrace_area_m2": np.round(area), "terrace_need_m3": np.round(p80["need"]),
        "usable_water_p80_m3": np.round(p80["usable"]), "limit": p80["limit"],
        "oil_kg_p80": np.round(p80["oil_kg"]), "gain_gross_p80_tnd": np.round(p80["gross"]),
        "gain_net_p80_tnd": np.round(p80["net"]), "gain_net_p50_tnd": np.round(p50["net"]),
        "gain_p10_tnd": np.round(q10), "gain_p50_tnd": np.round(q50), "gain_p90_tnd": np.round(q90),
        "npv_tnd": np.round([v[0] for v in vals]),
        "payback_year": pd.array([v[1] for v in vals], dtype="Int64"),
        "cost_per_m3_tnd": np.round(per_m3, 2), "max_loan_tnd": np.round(loan),
    })
    out["gain_sentence"] = [sentence(c, o, n, pb, a, b) for c, o, n, pb, a, b in zip(
        out["cost_estimate_tnd"], out["oil_kg_p80"], out["gain_net_p80_tnd"], out["payback_year"],
        out["gain_p10_tnd"], out["gain_p90_tnd"])]
    return out


def top10(out: pd.DataFrame) -> pd.DataFrame:
    t = out[out["recommended_action"].isin(WORKS)]
    return t.sort_values(["npv_tnd", "cost_per_m3_tnd"], ascending=[False, True]).head(10)


def merge_into_scored(out: pd.DataFrame):
    """Add the gain columns to jessour_scored.geojson (real nulls, integers where integer)."""
    path = OUTPUTS / "jessour_scored.geojson"
    gj = json.loads(path.read_text())
    rec = out.set_index("jessr_id")
    cols = OUT_COLS + ["cost_method", "cost_estimate_tnd", "maintenance_tnd_year"]
    for ft in gj["features"]:
        r = rec.loc[ft["properties"]["jessr_id"]]
        for c in cols:
            v = r[c]
            if v is None or v is pd.NA or (isinstance(v, float) and np.isnan(v)):
                v = None
            elif isinstance(v, (np.floating, float)):
                v = float(v) if c == "cost_per_m3_tnd" else int(round(float(v)))
            elif isinstance(v, np.integer):
                v = int(v)
            ft["properties"][c] = v
    path.write_text(json.dumps(gj, ensure_ascii=False))


def charts(cfg, row: pd.Series, mc_net: np.ndarray):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import plotly.graph_objects as go
    g = cfg["gain"]
    jid = row["jessr_id"]
    harvest = row["gain_gross_p80_tnd"] * g["harvest_cost_share"]
    # 1 waterfall
    steps = [("Gross (P80)", row["gain_gross_p80_tnd"]), ("Harvest cost", -harvest),
             ("Maintenance", -row["maintenance_tnd_year"])]
    f, ax = plt.subplots(figsize=(7, 4))
    run = 0
    for i, (lab, v) in enumerate(steps):
        ax.bar(i, v, bottom=run if v < 0 else 0, color="#3e7a2f" if v >= 0 else "#b03a2e")
        run += v
    ax.bar(len(steps), run, color="#1f6a86")
    ax.set_xticks(range(len(steps) + 1), [s[0] for s in steps] + ["Net"])
    ax.set(ylabel="TND / year", title=f"{jid}: from oil to net gain (safe year)")
    f.tight_layout(); f.savefig(CHARTS / "gain_waterfall.png", dpi=150); plt.close(f)
    go.Figure(go.Waterfall(x=[s[0] for s in steps] + ["Net"], y=[s[1] for s in steps] + [run],
                           measure=["absolute", "relative", "relative", "total"])).update_layout(
        template="plotly_white", title=f"{jid}: from oil to net gain (safe year)", yaxis_title="TND / year").write_html(
        CHARTS / "gain_waterfall.html", include_plotlyjs="cdn")
    # 2 cumulative discounted cash flow
    _, pb, cum = value_over_time(row["gain_net_p80_tnd"], row["cost_estimate_tnd"], row["recommended_action"], g)
    yrs = np.arange(1, g["lifetime_years"] + 1)
    f, ax = plt.subplots(figsize=(7, 4))
    ax.plot(yrs, cum, color="#1f6a86", lw=2, label="cumulative discounted gain")
    ax.axhline(row["cost_estimate_tnd"], color="#b03a2e", ls="--", label=f"cost {row['cost_estimate_tnd']:,.0f} TND")
    if pb:
        ax.axvline(pb, color="#3e7a2f", ls=":", label=f"payback year {pb}")
    ax.set(xlabel="year", ylabel="TND", title=f"{jid}: discounted cash flow, {g['lifetime_years']} years")
    ax.legend(); f.tight_layout(); f.savefig(CHARTS / "gain_cashflow.png", dpi=150); plt.close(f)
    fig = go.Figure([go.Scatter(x=yrs, y=cum, name="cumulative discounted gain")])
    fig.add_hline(y=float(row["cost_estimate_tnd"]), line_dash="dash", annotation_text="cost")
    if pb:
        fig.add_vline(x=pb, line_dash="dot", annotation_text=f"payback {pb}")
    fig.update_layout(template="plotly_white", title=f"{jid}: discounted cash flow", xaxis_title="year",
                      yaxis_title="TND").write_html(CHARTS / "gain_cashflow.html", include_plotlyjs="cdn")
    # 3 Monte Carlo
    q = np.percentile(mc_net, [10, 50, 90])
    f, ax = plt.subplots(figsize=(7, 4))
    ax.hist(mc_net, bins=40, color="#7fb3d5", edgecolor="white")
    for v, lab in zip(q, ("P10", "P50", "P90")):
        ax.axvline(v, color="#1f6a86", ls="--"); ax.text(v, ax.get_ylim()[1] * 0.95, f" {lab} {v:,.0f}", fontsize=8)
    ax.set(xlabel="net gain, normal year (TND / year)", ylabel="samples", title=f"{jid}: Monte Carlo ({len(mc_net)} runs)")
    f.tight_layout(); f.savefig(CHARTS / "gain_montecarlo.png", dpi=150); plt.close(f)
    fig = go.Figure([go.Histogram(x=mc_net, nbinsx=40)])
    for v, lab in zip(q, ("P10", "P50", "P90")):
        fig.add_vline(x=float(v), line_dash="dash", annotation_text=lab)
    fig.update_layout(template="plotly_white", title=f"{jid}: Monte Carlo net gain",
                      xaxis_title="TND / year").write_html(CHARTS / "gain_montecarlo.html", include_plotlyjs="cdn")


def checks(cfg, df_in: pd.DataFrame, out: pd.DataFrame) -> list[str]:
    res = []

    def check(name, ok):
        res.append(f"[{'PASS' if ok else 'FAIL'}] {name}")

    check("usable_water_p80_m3 <= terrace_need_m3", (out["usable_water_p80_m3"] <= out["terrace_need_m3"]).all())
    check("gain_p10 <= gain_p50 <= gain_p90",
          ((out["gain_p10_tnd"] <= out["gain_p50_tnd"]) & (out["gain_p50_tnd"] <= out["gain_p90_tnd"])).all())
    check("no negative usable water", (out["usable_water_p80_m3"] >= 0).all())
    c2 = json.loads(json.dumps(cfg))
    c2["gain"]["oil_price_tnd_kg"] *= 2
    sub = df_in.head(50)
    a, b = compute(cfg, sub), compute(c2, sub)
    check("doubling oil_price_tnd_kg doubles gain_gross_p80_tnd",
          np.allclose(b["gain_gross_p80_tnd"], 2 * a["gain_gross_p80_tnd"], atol=1.0))
    check("every row has a gain_sentence", out["gain_sentence"].notna().all() and (out["gain_sentence"] != "").all())
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    args = ap.parse_args()
    cfg = load_config(args.config)
    df = load_inputs(cfg)
    out = compute(cfg, df)
    out.to_csv(OUTPUTS / "economics.csv", index=False)
    merge_into_scored(out)
    t = top10(out)
    t.to_csv(OUTPUTS / "top10.csv", index=False)
    top1 = t.iloc[0]
    g = cfg["gain"]
    i = df.index[df["jessr_id"] == top1["jessr_id"]][0]
    _, mc = monte_carlo(df.loc[[i], "runoff_p50_m3"].to_numpy(float), df.loc[[i], "rain_mean_mm"].to_numpy(float),
                        np.array([top1["terrace_area_m2"]], float), np.array([top1["maintenance_tnd_year"]], float), g)
    charts(cfg, top1, mc[0])
    decision("Gain (step 11_gain): terrace area = dike length × gain.terrace_depth_m (no observed terrace "
             "areas yet); water in = runoff + rain on the terrace; olive oil from water productivity; costs from "
             "cost_model.economics(); Monte Carlo on runoff, water productivity, oil yield and price.")
    ck = checks(cfg, df, out)
    summary = [
        f"jessour: {len(out)}",
        f"top-10 total cost: {t['cost_estimate_tnd'].sum():,.0f} TND",
        f"top-10 total yearly net gain (P80): {t['gain_net_p80_tnd'].sum():,.0f} TND",
        f"median payback year: {pd.Series(out['payback_year']).dropna().median()}",
        f"share limit == terrace: {(out['limit'] == 'terrace').mean():.1%}",
        f"top-1 {top1['jessr_id']}: {top1['gain_sentence']}",
    ]
    print("\n".join(ck + [""] + summary))
    qc_report("11_gain", out, ["terrace_area_m2", "terrace_need_m3", "usable_water_p80_m3", "limit", "oil_kg_p80",
                               "gain_net_p80_tnd", "gain_p10_tnd", "gain_p90_tnd", "npv_tnd", "payback_year",
                               "cost_per_m3_tnd", "max_loan_tnd"], ck + summary)


if __name__ == "__main__":
    main()
