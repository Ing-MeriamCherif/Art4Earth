"""Step 9: merge every signal, decide the recommended action, export the app/pitch files.

Out: outputs/jessour_scored.geojson (EPSG:4326, one Point per jessr, contract columns),
     outputs/catchments.geojson (polygons), outputs/top10.csv, hero charts (PNG + HTML).
"""
from __future__ import annotations

import argparse
import json

import geopandas as gpd
import numpy as np
import pandas as pd

from common import (CHARTS, INTERIM, OUTPUTS, PROCESSED, QC, decision, load_config, load_module, metric_crs, resolve,
                    RAIN_MAP, expand_rain, load_rain, qc_report, vision_conf)

H = load_config()["horizon"]["year"]      # forecast horizon (last forecast year)

CONTRACT = [
    "jessr_id", "lon", "lat", "confidence", "source", "tile_id",
    "catchment_method", "catchment_area_m2", "slope_mean_deg", "elevation_m",
    "dist_village_m", "dist_road_m",
    "rain_mean_mm", "rain_trend_mm_decade", "rain_trend_signif",
    "heavy10_trend_days_decade",
    "runoff_p50_m3", "runoff_p80_m3", "runoff_p80_low_m3", "runoff_p80_high_m3",
    "need_m3", "reliability_pct", "reliability_low_pct", "reliability_high_pct", "years_out_of_10",
    "ndvi_trend", "ndvi_contrast", "contrast_trend", "condition", "early_warning",
    "abandon_risk_pct",
    f"runoff_p80_{H}_m3", f"reliability_{H}_pct", f"years_out_of_10_{H}",
    "recommended_action", "action_reason", "pitch_sentence",
    "param_threshold_mm", "param_runoff_coef",
]
INT_COLS = ["catchment_area_m2", "elevation_m", "dist_village_m", "dist_road_m", "runoff_p50_m3",
            "runoff_p80_m3", "runoff_p80_low_m3", "runoff_p80_high_m3", "need_m3", f"runoff_p80_{H}_m3"]
PCT_COLS = ["reliability_pct", "reliability_low_pct", "reliability_high_pct", "abandon_risk_pct",
            f"reliability_{H}_pct", "rain_mean_mm", "rain_trend_mm_decade", "slope_mean_deg"]
STATUS = {
    "repair_now": "It is still working but drying: repair now.",
    "maintain": "It is working: keep maintaining it.",
    "restore": "It is degrading but the water is still there: restore it.",
    "rebuild": "It is abandoned but the water is still there: rebuild it.",
    "alternative": "Its water will not be reliable enough: a cistern or recharge structure is a better bet.",
}


def merge_all() -> gpd.GeoDataFrame:
    pts = gpd.read_file(INTERIM / "jessour_points.geojson")
    cat = gpd.read_file(INTERIM / "catchments.geojson").drop(columns=["geometry", "need_m3"], errors="ignore")
    df = pts.merge(cat, on="jessr_id", how="left")
    for f in (INTERIM / "context.csv", PROCESSED / "trends.csv", PROCESSED / "forecast_water.csv",
              PROCESSED / "ndvi_signals.csv", PROCESSED / "risk.csv", PROCESSED / "climate_horizon.csv"):
        if f.exists():
            df = df.merge(pd.read_csv(f, dtype={"jessr_id": str}), on="jessr_id", how="left")
    return gpd.GeoDataFrame(df, geometry="geometry", crs=pts.crs)


RANK = {"green": 0, "orange": 1, "red": 2}


def site_factors(cfg, df: gpd.GeoDataFrame) -> pd.DataFrame:
    """Downstream benefit (buildings nearby), heritage nearby, ML future degradation."""
    pc = cfg["priority"]
    pts = df.to_crs(metric_crs(cfg))[["jessr_id", "geometry"]]
    osm = resolve(cfg["points"]["osm_dir"])
    out = pd.DataFrame({"jessr_id": df["jessr_id"]})
    b = osm / "buildings.geojson"
    if b.exists():
        bl = gpd.read_file(b).to_crs(pts.crs)
        bl["geometry"] = bl.geometry.centroid
        j = gpd.sjoin(gpd.GeoDataFrame(pts, geometry=pts.buffer(pc["downstream_radius_m"])), bl[["geometry"]],
                      predicate="contains")
        out["buildings_1km"] = out["jessr_id"].map(j.groupby("jessr_id").size()).fillna(0).astype(int).values
    else:
        out["buildings_1km"] = 0
    h = osm / "heritage.geojson"
    if h.exists():
        hg = gpd.read_file(h).to_crs(pts.crs)
        dist = pts.geometry.distance(hg.geometry.union_all())
        out["heritage_near"] = (dist <= pc["heritage_radius_m"]).values
    else:
        out["heritage_near"] = False
    ml = PROCESSED / "ndvi_ml_forecast.csv"
    met = QC / "ndvi_ml_metrics.json"
    skill = json.loads(met.read_text()).get("skill_vs_naive_pct", -1) if met.exists() else -1
    if ml.exists():
        m = pd.read_csv(ml).set_index("jessr_id")
        today = m["condition_ml_today"].map(RANK)
        out["ml_degrades_2030"] = out["jessr_id"].map(m["condition_ml_2030"].map(RANK) > today).fillna(False)
        out["ml_degrades_horizon"] = out["jessr_id"].map(m[f"condition_ml_{H}"].map(RANK) > today).fillna(False)
        out[f"condition_ml_{H}"] = out["jessr_id"].map(m[f"condition_ml_{H}"])
    if not ml.exists() or skill <= 0:
        decision(f"ML vegetation forecast not used in decisions: its skill vs the naive forecast is {skill}% "
                 "(it must beat 'each terrace keeps its average' to be used).")
        out["ml_degrades_2030"] = False
        out["ml_degrades_horizon"] = False
    return out


def pct_rank(s: pd.Series, higher_better: bool = True) -> pd.Series:
    r = s.rank(pct=True)
    return (r if higher_better else 1 - r).fillna(0.5)


def priority(cfg, df: pd.DataFrame) -> pd.DataFrame:
    """0-100 priority score from weighted site factors (weights in config `priority`)."""
    pc = cfg["priority"]
    w = pc["weights"]
    rel = df[f"reliability_{H}_pct"].fillna(df["reliability_pct"])
    comp = pd.DataFrame(index=df.index)
    comp["s_water"] = pct_rank(df[f"runoff_p80_{H}_m3"].fillna(df["runoff_p80_m3"]) * rel / 100)
    cs = pc["condition_score"]
    comp["s_condition"] = np.where(df["recommended_action"] == "repair_now", cs["repair_now"],
                                   df["condition"].map(cs).fillna(0.5))
    comp["s_future_degradation"] = df["ml_degrades_horizon"].astype(float)
    comp["s_downstream"] = pct_rank(df["buildings_1km"])
    comp["s_access"] = pct_rank(df["dist_road_m"], higher_better=False)
    comp["s_heritage"] = df["heritage_near"].astype(float)
    comp["s_confidence"] = pct_rank(df["confidence"])
    score = sum(w[k] * comp[f"s_{k}"] for k in w) / sum(w.values())
    comp["priority_score"] = (100 * score).round(1)
    # an "alternative" site is not a jessr investment: rank it last
    comp.loc[df["recommended_action"] == "alternative", "priority_score"] = (
        comp["priority_score"] * 0.3).round(1)
    return comp


def decide(row: pd.Series, ok: float) -> tuple[str, str]:
    rel_h = row.get(f"reliability_{H}_pct")
    rel = rel_h if pd.notna(rel_h) else row.get("reliability_pct")
    when = f"by {H}" if pd.notna(rel_h) else "today"
    rel_txt = f"{rel:.0f}%" if pd.notna(rel) else "unknown"
    cond = row.get("condition")
    cond = cond if isinstance(cond, str) else None
    if cond == "green" and bool(row.get("ml_degrades_2030")) is True:
        return "repair_now", (f"Green today, but the ML vegetation forecast sees it degrading by 2030 under the "
                              f"drier climate; water reliability {when} {rel_txt}.")
    if bool(row.get("early_warning")) is True:
        return "repair_now", (f"Vegetation is still green but falling on the terrace faster than around it; "
                              f"water reliability {when} {rel_txt}.")
    if cond == "green":
        return "maintain", f"Terrace clearly greener than its surroundings and stable; reliability {when} {rel_txt}."
    good = pd.notna(rel) and rel >= ok
    if cond == "orange" and good:
        return "restore", f"Terrace losing its green contrast, but water reliability {when} is {rel_txt} (≥ {ok:.0f}%)."
    if cond == "red" and good:
        return "rebuild", f"Terrace no greener than its surroundings, but water reliability {when} is {rel_txt} (≥ {ok:.0f}%)."
    if cond is None and good:
        return "restore", f"Condition unknown (too few clear images); water reliability {when} is {rel_txt} (≥ {ok:.0f}%)."
    return "alternative", f"Water reliability {when} only {rel_txt} (< {ok:.0f}%): the dike alone will not meet the need."


def pitch(row: pd.Series) -> str:
    def n(v):
        return f"{v:,.0f}" if pd.notna(v) else "?"
    s = (f"This jessr gives about {n(row['runoff_p50_m3'])} m³ in a normal year, at least "
         f"{n(row['runoff_p80_m3'])} m³ in 8 years out of 10. It meets its need in "
         f"{n(row['years_out_of_10'])} years out of 10.")
    if pd.notna(row.get(f"years_out_of_10_{H}")):
        s += f" By {H} that becomes {n(row[f'years_out_of_10_{H}'])} years out of 10."
    return s + " " + STATUS[row["recommended_action"]]


def clean(df: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    for c in CONTRACT:
        if c not in df:
            df[c] = np.nan
    for c in INT_COLS:
        df[c] = df[c].round(0).astype("Int64")
    for c in PCT_COLS:
        df[c] = df[c].astype(float).round(1)
    for c in ("ndvi_trend", "ndvi_contrast", "contrast_trend", "heavy10_trend_days_decade"):
        df[c] = df[c].astype(float).round(4)
    df["years_out_of_10"] = df["years_out_of_10"].astype("Int64")
    df[f"years_out_of_10_{H}"] = df[f"years_out_of_10_{H}"].round(0).astype("Int64")
    for c in ("rain_trend_signif", "early_warning"):
        df[c] = df[c].astype("boolean")
    for c in ("tile_id", "condition", "source", "catchment_method"):
        df[c] = df[c].where(df[c].notna() & (df[c].astype(str) != ""), None)
    return df


def write_geojson(df: gpd.GeoDataFrame, path) -> None:
    """GeoJSON with real nulls (never empty strings / NaN)."""
    feats = []
    for _, r in df.iterrows():
        props = {}
        for c in CONTRACT:
            v = r[c]
            if v is None or v is pd.NA or (isinstance(v, float) and np.isnan(v)):
                v = None
            elif isinstance(v, (np.integer,)):
                v = int(v)
            elif isinstance(v, (np.floating,)):
                v = float(v)
            elif isinstance(v, (np.bool_,)):
                v = bool(v)
            props[c] = v
        feats.append({"type": "Feature", "properties": props,
                      "geometry": {"type": "Point", "coordinates": [float(r["lon"]), float(r["lat"])]}})
    path.write_text(json.dumps({"type": "FeatureCollection", "name": "jessour_scored",
                                "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
                                "features": feats}, ensure_ascii=False))


# ---------------------------------------------------------------- hero charts
def hero_charts(cfg, hero: pd.Series) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import plotly.graph_objects as go

    jid = hero["jessr_id"]
    made = []

    def save(fig_mpl, fig_go, name):
        fig_mpl.tight_layout()
        fig_mpl.savefig(CHARTS / f"{name}.png", dpi=150)
        plt.close(fig_mpl)
        fig_go.update_layout(template="plotly_white", title=fig_go.layout.title.text)
        fig_go.write_html(CHARTS / f"{name}.html", include_plotlyjs="cdn")
        made.append(name)

    # 1. yearly rain + trend
    yp = PROCESSED / "rain_yearly.csv"
    if yp.exists():
        y = pd.read_csv(yp)
        sid = pd.read_csv(RAIN_MAP).set_index("jessr_id")["series_id"].get(jid)
        y = y[y["series_id"] == sid].sort_values("hy")
        slope = (hero.get("rain_trend_mm_decade") or 0) / 10
        mid = y["hy"].median()
        trend = y["rain_mm"].median() + slope * (y["hy"] - mid)
        lab = [f"{h}-{str(h + 1)[2:]}" for h in y["hy"]]
        f, ax = plt.subplots(figsize=(9, 3.5))
        ax.bar(lab, y["rain_mm"], color="#5b8db8")
        ax.plot(lab, trend, color="#c0392b", lw=2, label=f"trend {hero.get('rain_trend_mm_decade', 0):+.1f} mm/decade")
        ax.set(ylabel="rain (mm / hydrological year)", title=f"{jid}: yearly rainfall (CHIRPS)")
        ax.tick_params(axis="x", rotation=90, labelsize=7)
        ax.legend()
        g = go.Figure([go.Bar(x=lab, y=y["rain_mm"], name="rain (mm)"),
                       go.Scatter(x=lab, y=trend, name="Sen trend", line=dict(color="#c0392b"))])
        g.update_layout(title=f"{jid}: yearly rainfall", yaxis_title="mm")
        save(f, g, "hero_rain_yearly")

    # 2. runoff distribution with P50 / P80
    wm = load_module("04_water_model")
    rain_s, smap = load_rain()
    rain = expand_rain(rain_s, smap, [jid])
    area = pd.Series({jid: hero["catchment_area_m2"]})
    yr = wm.yearly_runoff(rain, area, cfg["water"]["p_threshold_mm"], cfg["water"]["runoff_coef"],
                          cfg["hydro_year_start_month"])
    v = yr["runoff_m3"]
    f, ax = plt.subplots(figsize=(7, 3.5))
    ax.hist(v, bins=15, color="#7fb3d5", edgecolor="white")
    for val, name, col in ((hero["runoff_p50_m3"], "P50", "#1f618d"), (hero["runoff_p80_m3"], "P80", "#c0392b"),
                           (hero["need_m3"], "need", "#27ae60")):
        ax.axvline(val, color=col, lw=2, ls="--", label=f"{name} = {val:,.0f} m³")
    ax.set(xlabel="runoff captured (m³ / year)", ylabel="years", title=f"{jid}: yearly runoff, {len(v)} years")
    ax.legend()
    g = go.Figure([go.Histogram(x=v, nbinsx=15, name="years")])
    for val, name in ((hero["runoff_p50_m3"], "P50"), (hero["runoff_p80_m3"], "P80"), (hero["need_m3"], "need")):
        g.add_vline(x=float(val), line_dash="dash", annotation_text=f"{name} {val:,.0f} m³")
    g.update_layout(title=f"{jid}: yearly runoff distribution", xaxis_title="m³ / year")
    save(f, g, "hero_runoff_distribution")

    # 3. NDVI terrace vs ring
    npth = PROCESSED / "ndvi_yearly.csv"
    if npth.exists():
        nd = pd.read_csv(npth)
        nd = nd[nd["jessr_id"] == jid].sort_values("year")
        f, ax = plt.subplots(figsize=(7, 3.5))
        ax.plot(nd["year"], nd["ndvi_terrace"], "o-", color="#27ae60", label="terrace (30 m)")
        ax.plot(nd["year"], nd["ndvi_ring"], "o-", color="#a0855b", label="surroundings (30–100 m)")
        ax.set(xlabel="year", ylabel="max spring NDVI", title=f"{jid}: terrace vs surroundings")
        ax.legend()
        g = go.Figure([go.Scatter(x=nd["year"], y=nd["ndvi_terrace"], name="terrace", mode="lines+markers"),
                       go.Scatter(x=nd["year"], y=nd["ndvi_ring"], name="surroundings", mode="lines+markers")])
        g.update_layout(title=f"{jid}: spring NDVI, terrace vs surroundings", yaxis_title="NDVI")
        save(f, g, "hero_ndvi")

    # 4. reliability today vs the horizon
    labels, vals = ["today"], [hero["reliability_pct"]]
    for c, lab in ((f"reliability_{H}_pct", f"{H} SSP2-4.5"), (f"reliability_{H}_pct_ssp585", f"{H} SSP5-8.5")):
        if pd.notna(hero.get(c)):
            labels.append(lab)
            vals.append(hero[c])
    f, ax = plt.subplots(figsize=(5, 3.5))
    ax.bar(labels, vals, color=["#1f618d", "#e67e22", "#c0392b"][: len(vals)])
    for i, val in enumerate(vals):
        ax.text(i, val + 1, f"{val / 10:.0f}/10 yrs", ha="center")
    ax.set(ylim=(0, 105), ylabel="years the need is met (%)", title=f"{jid}: reliability")
    g = go.Figure([go.Bar(x=labels, y=vals, text=[f"{x / 10:.0f}/10" for x in vals])])
    g.update_layout(title=f"{jid}: reliability today vs {H}", yaxis_title="%", yaxis_range=[0, 100])
    save(f, g, "hero_reliability")
    return made


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    args = ap.parse_args()
    cfg = load_config(args.config)
    ok = cfg["decision"]["reliability_ok_pct"]
    df = merge_all()
    if f"reliability_{H}_pct" not in df or df[f"reliability_{H}_pct"].isna().all():
        decision(f"{H} reliability missing: recommended_action uses today's reliability_pct.")
    decision("Jessr with unknown NDVI condition (too few clear images) get 'restore' if reliability ≥ 50 %, "
             "else 'alternative' (the spec rules do not cover them).")
    df = df.merge(site_factors(cfg, df), on="jessr_id", how="left")
    acts = df.apply(lambda r: decide(r, ok), axis=1, result_type="expand")
    df["recommended_action"], df["action_reason"] = acts[0], acts[1]
    pr = priority(cfg, df)
    df = pd.concat([df, pr], axis=1)
    df["priority_rank"] = df["priority_score"].rank(ascending=False, method="first").astype(int)
    keep = ["jessr_id", "recommended_action", "action_reason", "priority_score", "priority_rank",
            "buildings_1km", "heritage_near", "ml_degrades_2030", "ml_degrades_horizon"] + list(pr.columns[:-1])
    pd.DataFrame(df[[c for c in keep if c in df]]).to_csv(PROCESSED / "decision.csv", index=False)
    decision(f"Priority score 0-100 = weighted site factors (config `priority`: water {H}, condition, ML "
             "future degradation, downstream buildings within 1 km, road access, heritage within 500 m, "
             "detection confidence); 'alternative' sites ×0.3.")
    df["pitch_sentence"] = df.apply(pitch, axis=1)
    raw = df.copy()
    df = clean(df)

    out = OUTPUTS / "jessour_scored.geojson"
    write_geojson(df, out)
    cat = gpd.read_file(INTERIM / "catchments.geojson").to_crs("EPSG:4326")
    cat.merge(df[["jessr_id", "recommended_action", "condition"]], on="jessr_id").to_file(
        OUTPUTS / "catchments.geojson", driver="GeoJSON")

    tmc = cfg["decision"]["top10_min_conf"]
    tmc = vision_conf(cfg, "conf_precision75", 0.0) if tmc == "auto" else float(tmc)
    decision(f"Top 10 only from detections with confidence >= {tmc:.2f} (vision team threshold where about "
             "3 detections in 4 are real dikes), so donors are not sent to a false jessr.")
    pool = raw[raw["recommended_action"].isin(["restore", "repair_now"]) & (raw["confidence"] >= tmc)].copy()
    if pool.empty:
        pool = raw.copy()
        decision("No restore/repair_now jessr: top10 and hero taken from all jessr.")
    pool["priority"] = pool["priority_score"]
    top = pool.sort_values("priority", ascending=False).head(10)
    top[["jessr_id", "lon", "lat", "confidence", "recommended_action", "runoff_p50_m3", "runoff_p80_m3",
         "reliability_pct", f"reliability_{H}_pct", "condition", "priority", "buildings_1km", "dist_road_m",
         "pitch_sentence"]].round(
        {"runoff_p50_m3": 0, "runoff_p80_m3": 0, "reliability_pct": 1, f"reliability_{H}_pct": 1,
         "priority": 1}).to_csv(
        OUTPUTS / "top10.csv", index=False)
    hero = raw.set_index("jessr_id").loc[top.iloc[0]["jessr_id"]].copy()
    hero["jessr_id"] = top.iloc[0]["jessr_id"]
    charts = hero_charts(cfg, hero)
    (OUTPUTS / "hero.json").write_text(json.dumps({"jessr_id": hero["jessr_id"],
                                                   "pitch_sentence": hero["pitch_sentence"]}, ensure_ascii=False))
    qc_report("09_decision_export", df, ["recommended_action", "condition", "runoff_p80_m3",
                                         "reliability_pct", f"reliability_{H}_pct"],
              ["recommended_action: " + str(df["recommended_action"].value_counts().to_dict()),
               f"hero: {hero['jessr_id']}: {hero['pitch_sentence']}",
               f"charts: {charts}", f"written: {out}"])


if __name__ == "__main__":
    main()
