"""Step 11: trust report. How far can the results be relied on?

Each check gets GREEN / ORANGE / RED from thresholds in config.yaml (`validation`) and a
plain-language meaning. Checks:
  1 backtest     fit the water model on early years, test on later unseen years:
                 P80 / P50 coverage and reliability error
  2 uncertainty  width of the bootstrap 95 % interval on P80
  3 sensitivity  how much "years out of 10" moves with the guessed parameters
  4 climate      CMIP6 historical runs vs CHIRPS; do the models agree on the direction
  5 data         share of real D8 catchments
  6 condition    share of sites keeping their colour if NDVI thresholds move ±20 %
  7 gauges       CHIRPS vs rain gauges (if step 3 ran)
  8 risk model   spatial-CV ROC-AUC (if step 7 trained)
  9 detection    YOLO precision / recall (when provided in outputs/qc/detection_metrics.json)

Out: outputs/qc/trust_report.csv, outputs/qc/11_validation.txt
"""
from __future__ import annotations

import argparse
import copy
import json
import re

import geopandas as gpd
import numpy as np
import pandas as pd

from common import INTERIM, PROCESSED, QC, load_config, load_module, load_rain, resolve, vision_conf

ROWS: list[dict] = []


def light(value, limits, higher_is_better=False) -> str:
    if value is None or not np.isfinite(value):
        return "N/A"
    g, o = limits
    if higher_is_better:
        return "GREEN" if value >= g else "ORANGE" if value >= o else "RED"
    return "GREEN" if value <= g else "ORANGE" if value <= o else "RED"


def add(area, check, value, target, status, meaning):
    ROWS.append({"area": area, "check": check, "value": value, "target": target,
                 "status": status, "meaning": meaning})


def coverage(test: pd.DataFrame, col: str) -> float:
    """% of (site, year) pairs where the observed volume reached the forecast quantile."""
    return 100 * float((test["runoff_m3"] >= test[col] - 1e-9).mean())


def backtest(cfg, wm, rain, smap, cat, v):
    w = cfg["water"]
    area = cat.set_index("jessr_id")["catchment_area_m2"]
    split = pd.Timestamp(v["backtest_split"])
    d = pd.to_datetime(rain["date"])
    fit = wm.run(rain[d < split], cat, cfg, v["n_boot"], smap).set_index("jessr_id")
    unit = wm.yearly_runoff(rain[d >= split], pd.Series(1.0, index=rain["series_id"].unique()),
                            w["p_threshold_mm"], w["runoff_coef"], cfg["hydro_year_start_month"])
    yr = smap.merge(unit, on="series_id")
    yr["runoff_m3"] = yr["runoff_m3"] * yr["jessr_id"].map(area)
    t = yr.join(fit[["runoff_p50_m3", "runoff_p80_m3", "need_m3", "reliability_pct"]], on="jessr_id")
    n_years = t["hy"].nunique()
    c80, c50 = coverage(t, "runoff_p80_m3"), coverage(t, "runoff_p50_m3")
    met = t.assign(met=t["runoff_m3"] >= t["need_m3"]).groupby("jessr_id").agg(
        obs=("met", "mean"), pred=("reliability_pct", "first"))
    mae = float((met["pred"] - 100 * met["obs"]).abs().mean())
    span = f"fit {d.min().year}-{split.year}, tested on {n_years} unseen years"
    add("water", "P80 reached in unseen years (%)", round(c80, 1), "80",
        light(abs(c80 - 80), v["p80_coverage_err_pts"]),
        f"'At least Y m³ in 8 years out of 10' held in {c80:.0f}% of unseen years ({span}).")
    add("water", "P50 reached in unseen years (%)", round(c50, 1), "50",
        light(abs(c50 - 50), v["p50_coverage_err_pts"]),
        f"The normal-year volume was reached in {c50:.0f}% of unseen years.")
    add("water", "reliability error on unseen years (pts)", round(mae, 1), "< 10",
        light(mae, v["reliability_mae_pts"]),
        f"'Meets its need N years out of 10' was off by {mae:.1f} points on average "
        f"(predicted {met['pred'].mean():.0f}%, observed {100 * met['obs'].mean():.0f}%).")


def uncertainty(fw, v):
    rel = ((fw["runoff_p80_high_m3"] - fw["runoff_p80_low_m3"]) / fw["runoff_p80_m3"].replace(0, np.nan)).median()
    add("water", "P80 95% interval width / P80", round(float(rel), 2), "< 0.5",
        light(rel, v["p80_ci_rel_width"]),
        f"With 34 years of rain the P80 volume is known to about ±{50 * rel:.0f}% (statistical part only).")


def sensitivity(cfg, wm, rain, smap, cat, v):
    meds, tots = [], []
    for th in v["sensitivity_threshold_mm"]:
        for rc in v["sensitivity_runoff_coef"]:
            c = copy.deepcopy(cfg)
            c["water"].update(p_threshold_mm=th, runoff_coef=rc)
            o = wm.run(rain, cat, c, 0, smap)
            meds.append(float(o["years_out_of_10"].median()))
            tots.append(float(o["runoff_p80_m3"].sum()))
    rng_y = max(meds) - min(meds)
    fac = max(tots) / min(tots) if min(tots) > 0 else np.inf
    add("water", "years-out-of-10 range over guessed parameters", rng_y, "< 2",
        light(rng_y, v["sensitivity_years_range"]),
        f"Threshold {v['sensitivity_threshold_mm']} mm × runoff coef {v['sensitivity_runoff_coef']}: "
        f"median reliability moves between {min(meds):.0f} and {max(meds):.0f} /10, volumes by ×{fac:.1f}. "
        "Volumes are an order of magnitude until the coefficient is calibrated in the field.")


def climate(cfg, rain, smap, v):
    p = PROCESSED / "cmip6_monthly.csv"
    if not p.exists():
        add("horizon", "CMIP6 checks", None, "", "N/A", "Step 2-cmip6 not run.")
        return
    cm = pd.read_csv(p)
    h0, h1 = cfg["cmip6"]["hist"]
    d = pd.to_datetime(rain["date"])
    r = rain[(d.dt.year >= h0) & (d.dt.year <= h1)]
    per_series = r.groupby("series_id")["rain_mm"].sum() / (h1 - h0 + 1)
    obs = float(smap["series_id"].map(per_series).mean())
    hist = cm[cm["period"] == "hist"].groupby(["model", "scenario"])["pr_mm"].sum().groupby("model").first()
    bias = 100 * (hist / obs - 1)
    mab = float(bias.abs().mean())
    add("climate", "climate models vs observed rain, 1995-2014 (|bias| %)", round(mab, 1), "< 10",
        light(mab, v["cmip6_hist_bias_pct"]),
        f"Observed {obs:.0f} mm/yr; models {hist.min():.0f}–{hist.max():.0f} mm/yr. "
        "The delta method uses ratios, so this bias mostly cancels.")
    main = cfg["cmip6"]["main_scenario"]
    H, per = cfg["horizon"]["year"], cfg["horizon"]["period"]
    ann = cm[cm["scenario"] == main].groupby(["model", "period"])["pr_mm"].sum().unstack()
    change = ann[per] / ann["hist"] - 1
    agree = float(max((change < 0).mean(), (change > 0).mean()))
    direction = "drier" if (change < 0).mean() >= 0.5 else "wetter"
    add("horizon", f"models agreeing on direction to {H} ({main})", round(agree, 2), "≥ 0.8",
        light(agree, v["cmip6_sign_agreement"], higher_is_better=True),
        f"{int(round(agree * len(change)))}/{len(change)} models say {direction} for {cfg['cmip6'][per][0]}-"
        f"{cfg['cmip6'][per][1]} (change {100 * change.min():+.0f}% to {100 * change.max():+.0f}%). Near-term years are "
        "dominated by natural variability; projections cannot be checked against observations.")


def data_quality(v):
    cat = gpd.read_file(INTERIM / "catchments.geojson")
    share = float((cat["catchment_method"] == "d8").mean())
    add("data", "sites with a real D8 catchment", round(share, 2), "≥ 0.7",
        light(share, v["d8_share"], higher_is_better=True),
        f"{100 * share:.0f}% of catchments come from the terrain model; the rest use a 300 m buffer "
        "(their volumes are rougher).")
    pts = gpd.read_file(INTERIM / "jessour_points.geojson")
    proxy = pts["source"].str.startswith("osm_").mean()
    if proxy == 0:
        add("data", "sites from the detection model", 1.0, "1.0", "GREEN",
            f"All {len(pts)} sites come from the YOLO detections (see detection precision below).")
    if proxy > 0:
        add("data", "sites that are real detected jessour", round(1 - proxy, 2), "1.0", "RED",
            f"{100 * proxy:.0f}% of sites are OSM stand-ins (dams, farmland): numbers test the pipeline, "
            "they are not jessr results yet.")


def condition_stability(cfg, v):
    p = PROCESSED / "ndvi_yearly.csv"
    if not p.exists():
        return
    nd = load_module("06_ndvi")
    base = nd.signals(pd.read_csv(p), cfg).set_index("jessr_id")["condition"]
    same = []
    j = v["ndvi_threshold_jitter"]
    for f in (1 - j, 1 + j):
        c = copy.deepcopy(cfg)
        for k in ("green_min_contrast", "red_max_contrast"):
            c["ndvi"]["condition"][k] *= f
        alt = nd.signals(pd.read_csv(p), c).set_index("jessr_id")["condition"]
        same.append(float((alt == base).mean()))
    s = min(same)
    add("condition", f"sites keeping their colour if thresholds move ±{100 * j:.0f}%", round(s, 2), "≥ 0.8",
        light(s, v["ndvi_condition_stable"], higher_is_better=True),
        f"{100 * s:.0f}% keep the same green/orange/red. Thresholds are not yet checked against sites "
        "verified by eye, so the colours are indicative.")


def visual_check(cfg, v):
    """Agreement of the NDVI condition with dikes judged by eye on high-res tiles."""
    p = resolve(v["visual_check"]) if "visual_check" in v else None
    if p is None or not p.exists():
        add("condition", "agreement with visual check", None, "≥ 0.7", "N/A", "No visually checked sites.")
        return
    k = pd.read_csv(p)
    sig = pd.read_csv(PROCESSED / "ndvi_signals.csv").set_index("jessr_id")["condition"]
    real = k[k["eye"].isin(["green", "orange", "red"])]
    agree = float((real["jessr_id"].map(sig) == real["eye"]).mean())
    wrong_red = float(((real["jessr_id"].map(sig) == "red") & (real["eye"] != "red")).mean())
    add("condition", f"colour agrees with visual check ({len(real)} dikes)", round(agree, 2), "≥ 0.7",
        light(agree, [0.7, 0.5], True),
        f"{100 * agree:.0f}% match what a person sees on the high-res tiles; {100 * wrong_red:.0f}% of working or "
        "degrading dikes are still called abandoned. Thresholds tuned on these sites (leave-one-out 57%).")
    judged = k[k["eye"].isin(["green", "orange", "red", "fp"])]
    prec = float((judged["eye"] != "fp").mean())
    add("detection", f"detections that are real dikes, visual check ({len(judged)} boxes)", round(prec, 2), "≥ 0.7",
        light(prec, [0.7, 0.5], True),
        f"{(judged['eye'] == 'fp').sum()} of {len(judged)} boxes were houses, walls or tracks.")


def gauges(v):
    p = QC / "rain_validation.csv"
    if not p.exists():
        add("rain", "CHIRPS vs rain gauges (r)", None, "≥ 0.7", "N/A",
            "Not checked: gauge file missing (signaux/data/raw/pluviometrie.csv).")
        return
    r = pd.read_csv(p)
    rr, b = float(r["r_monthly"].mean()), float(r["bias_monthly"].mean())
    add("rain", "CHIRPS vs rain gauges (monthly r)", round(rr, 2), "≥ 0.7",
        light(rr, v["gauge_r"], higher_is_better=True),
        f"Satellite rain follows the gauges with r = {rr:.2f}, bias ratio {b:.2f}.")


def risk(v):
    p = PROCESSED / "risk_summary.txt"
    if not p.exists():
        add("risk", "abandonment model ROC-AUC (spatial CV)", None, "≥ 0.75", "N/A",
            "Not trained: fewer than 20 green or red sites.")
        return
    m = re.search(r"ROC-AUC = ([\d.]+) ± ([\d.]+)", p.read_text())
    auc = float(m.group(1)) if m else np.nan
    add("risk", "abandonment model ROC-AUC (spatial CV)", auc, "≥ 0.75",
        light(auc, v["risk_auc"], higher_is_better=True),
        f"On areas the model never saw, it ranks an abandoned site above a working one {100 * auc:.0f}% of the time "
        "(50% = coin toss).")


def detection(cfg):
    p = QC / "detection_metrics.json"
    if p.exists():
        m = json.loads(p.read_text())
        prec, rec, how = m.get("precision"), m.get("recall"), "outputs/qc/detection_metrics.json"
    else:
        try:
            vc = json.loads(resolve(cfg["points"]["vision_config"]).read_text())
            pm = [v_ for k, v_ in vc.items() if k.startswith("production_metrics")][0]
            prec, rec = pm["box_touches_dike"]
            sp, sr = pm["strict_iou50"]
            how = (f"vision team 5-fold CV at conf {vc.get('production_conf')}, 'box touches a real dike'; "
                   f"strict box overlap (IoU 0.5): P {sp:.2f} / R {sr:.2f}")
        except Exception:  # noqa: BLE001
            add("detection", "YOLO precision / recall", None, "", "N/A",
                "Not provided: no outputs/qc/detection_metrics.json and no vision best_config.json.")
            return
    add("detection", "detections that are real dikes (precision)", prec, "≥ 0.7",
        light(prec, [0.7, 0.5], True),
        f"About {100 * prec:.0f} in 100 detected sites are real dikes ({how}). The rest are false sites "
        "that also get a forecast.")
    add("detection", "real dikes that were found (recall)", rec, "≥ 0.7",
        light(rec, [0.7, 0.5], True),
        f"About {100 * rec:.0f} in 100 real dikes are on the map: zone totals are a lower bound.")
    pts = gpd.read_file(INTERIM / "jessour_points.geojson")
    hi = vision_conf(cfg, "conf_precision75", np.nan)
    if np.isfinite(hi):
        share = float((pts["confidence"] >= hi).mean())
        add("detection", f"sites with confidence ≥ {hi:.2f} (≈75 % precision)", round(share, 3), "info", "INFO",
            f"{(pts['confidence'] >= hi).sum()} of {len(pts)} sites are high-confidence; only these can enter the Top 10.")


def overlap(v):
    cat = gpd.read_file(INTERIM / "catchments.geojson")
    tot = float(cat.area.sum())
    uni = float(cat.geometry.union_all().area)
    fac = tot / uni if uni > 0 else np.nan
    add("water", "catchment double counting (sum of areas / union)", round(fac, 2), "< 1.5",
        light(fac, v["overlap_factor"]),
        f"Jessour sit in cascades, so a downstream catchment contains the upstream ones: adding all volumes "
        f"counts the same rain ×{fac:.1f}. Site numbers are right for each site alone; for a zone total use "
        f"the union ({uni / 1e6:.1f} km²), not the sum.")


def outlook_checks(cfg, rain, smap, v):
    p = PROCESSED / "cmip6_monthly.csv"
    if not p.exists():
        return
    cm = pd.read_csv(p)
    main = cfg["cmip6"]["main_scenario"]
    # has the projected drying started? observed 2015-2024 vs 1995-2014, against the interpolated models
    d = pd.to_datetime(rain["date"])
    per = lambda a, b: smap["series_id"].map(rain[(d.dt.year >= a) & (d.dt.year <= b)].groupby("series_id")
                                                 ["rain_mm"].sum() / (b - a + 1)).mean()
    obs = 100 * (per(2015, 2024) / per(1995, 2014) - 1)
    try:
        ol, cl = load_module("12_yearly_outlook"), load_module("08_climate_2050")
        w = cl.month_weights(rain)
        f = ol.year_factor(2019.5, ol.ratio_table(cm, cl, main, None, w), ol.centres(cfg))
        pred = 100 * (float(f @ (w / w.sum())) - 1)
    except Exception:  # noqa: BLE001
        pred = np.nan
    diff = abs(obs - pred) if np.isfinite(pred) else np.nan
    add("outlook", "observed vs projected rain change, 2015-2024 (pts)", round(diff, 1) if np.isfinite(diff) else None,
        "< 10", light(diff, v["recent_change_err_pts"]),
        f"Observed {obs:+.0f}% vs models {pred:+.0f}% compared with 1995-2014. Ten years is short, so this "
        "only checks the models are not clearly off.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    args = ap.parse_args()
    cfg = load_config(args.config)
    v = cfg["validation"]
    wm = load_module("04_water_model")
    rain, smap = load_rain()
    cat = pd.DataFrame(gpd.read_file(INTERIM / "catchments.geojson").drop(columns="geometry"))
    fw = pd.read_csv(PROCESSED / "forecast_water.csv")

    backtest(cfg, wm, rain, smap, cat, v)
    uncertainty(fw, v)
    sensitivity(cfg, wm, rain, smap, cat, v)
    climate(cfg, rain, smap, v)
    data_quality(v)
    condition_stability(cfg, v)
    visual_check(cfg, v)
    gauges(v)
    risk(v)
    detection(cfg)
    overlap(v)
    outlook_checks(cfg, rain, smap, v)

    rep = pd.DataFrame(ROWS)
    rep.to_csv(QC / "trust_report.csv", index=False)
    counts = rep["status"].value_counts().to_dict()
    lines = ["TRUST REPORT", f"lights: {counts}", ""]
    for r in rep.itertuples():
        val = "-" if r.value is None or (isinstance(r.value, float) and np.isnan(r.value)) else r.value
        lines.append(f"[{r.status:6s}] {r.area:9s} {r.check}: {val} (target {r.target})")
        lines.append(f"           {r.meaning}")
    text = "\n".join(lines)
    print(text)
    (QC / "11_validation.txt").write_text(text + "\n")


if __name__ == "__main__":
    main()
