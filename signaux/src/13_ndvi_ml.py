"""Step 13: ML vegetation forecast. How each terrace's green advantage responds to rain.

Target   contrast = spring NDVI terrace − NDVI surroundings (defines green / orange / red), per jessr-year.
Features season rain (Sep..Apr before the spring), previous season rain, season runoff into the
         terrace (m³ and m³ per m² of terrace), catchment area, slope, elevation, dike length,
         and the site's own baseline contrast (mean over training years only).
Model    HistGradientBoostingRegressor (scikit-learn), seed 42.
Validate train on 2018-2023, test on 2024-2026 (years never seen): R², MAE, condition accuracy,
         and skill against a naive forecast (each site keeps its baseline contrast).
Forecast for the horizon year (2030) and each scenario, the 34 observed seasons are scaled by the CMIP6
         monthly factor of that year (same as step 12); the predicted contrast of a typical season
         (median of the 34) gives the forecast condition.

Out: data/processed/ndvi_ml_forecast.csv, outputs/qc/ndvi_ml_metrics.json
"""
from __future__ import annotations

import argparse
import json

import geopandas as gpd
import numpy as np
import pandas as pd

from common import INTERIM, PROCESSED, QC, decision, load_config, load_module, load_rain, qc_report

FEATURES = ["rain_season_mm", "rain_prev_season_mm", "runoff_season_m3", "runoff_per_m2_terrace",
            "catchment_area_m2", "slope_mean_deg", "elevation_m", "length_m", "baseline_contrast"]


def season_table(rain: pd.DataFrame, months: list[int], threshold: float) -> pd.DataFrame:
    """Per series and spring year Y: rain and excess rain (above threshold) from Sep(Y-1) to Apr(Y)."""
    d = pd.to_datetime(rain["date"])
    keep = d.dt.month.isin(months)
    r = rain[keep].copy()
    dd = d[keep]
    r["spring_year"] = dd.dt.year + (dd.dt.month >= 9).astype(int)
    r["excess"] = (r["rain_mm"] - threshold).clip(lower=0)
    t = r.groupby(["series_id", "spring_year"]).agg(rain_season_mm=("rain_mm", "sum"),
                                                     excess_mm=("excess", "sum")).reset_index()
    t = t.sort_values(["series_id", "spring_year"])
    t["rain_prev_season_mm"] = t.groupby("series_id")["rain_season_mm"].shift(1)
    return t


def site_table(cfg) -> pd.DataFrame:
    pts = gpd.read_file(INTERIM / "jessour_points.geojson")
    cat = gpd.read_file(INTERIM / "catchments.geojson").drop(columns="geometry")
    s = pd.DataFrame(pts.drop(columns="geometry")).merge(pd.DataFrame(cat), on="jessr_id")
    s["length_m"] = s["length_m"].fillna(s["length_m"].median())
    s["terrace_area_m2"] = s["terrace_area_m2"].fillna(s["length_m"] * cfg["need"]["terrace_depth_m"])
    return s[["jessr_id", "catchment_area_m2", "slope_mean_deg", "elevation_m", "length_m", "terrace_area_m2"]]


def add_runoff(df: pd.DataFrame, coef: float) -> pd.DataFrame:
    df["runoff_season_m3"] = coef * df["excess_mm"] / 1000 * df["catchment_area_m2"]
    df["runoff_per_m2_terrace"] = df["runoff_season_m3"] / df["terrace_area_m2"].clip(lower=1)
    return df


def classify_contrast(c: float, cc: dict) -> str | None:
    """Condition from contrast only (the NDVI trend is not forecast)."""
    if not np.isfinite(c):
        return None
    return "red" if c < cc["red_max_contrast"] else "green" if c >= cc["green_min_contrast"] else "orange"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    args = ap.parse_args()
    cfg = load_config(args.config)
    mc, w = cfg["ndvi_ml"], cfg["water"]
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.metrics import mean_absolute_error, r2_score

    rain, smap = load_rain()
    seasons = season_table(rain, mc["season_months"], w["p_threshold_mm"])
    sites = site_table(cfg)
    nd = pd.read_csv(PROCESSED / "ndvi_yearly.csv")
    nd["contrast"] = nd["ndvi_terrace"] - nd["ndvi_ring"]
    df = (nd.dropna(subset=["contrast"]).merge(smap, on="jessr_id")
          .merge(seasons, left_on=["series_id", "year"], right_on=["series_id", "spring_year"])
          .merge(sites, on="jessr_id"))
    df = add_runoff(df, w["runoff_coef"])
    test = df["year"].isin(mc["test_years"])
    base = df[~test].groupby("jessr_id")["contrast"].mean()
    df["baseline_contrast"] = df["jessr_id"].map(base)
    df = df.dropna(subset=["baseline_contrast"])
    test = df["year"].isin(mc["test_years"])

    def model():
        return HistGradientBoostingRegressor(max_iter=mc["max_iter"], learning_rate=mc["learning_rate"],
                                             max_depth=mc["max_depth"], random_state=cfg["seed"])

    m = model().fit(df.loc[~test, FEATURES], df.loc[~test, "contrast"])
    y, p = df.loc[test, "contrast"], m.predict(df.loc[test, FEATURES])
    naive = df.loc[test, "baseline_contrast"]
    cc = cfg["ndvi"]["condition"]
    cls_true = [classify_contrast(v, cc) for v in y]
    cls_pred = [classify_contrast(v, cc) for v in p]
    cls_naive = [classify_contrast(v, cc) for v in naive]
    mae, mae_naive = mean_absolute_error(y, p), mean_absolute_error(y, naive)
    metrics = {
        "train_years": sorted(df.loc[~test, "year"].unique().tolist()),
        "test_years": mc["test_years"], "n_train": int((~test).sum()), "n_test": int(test.sum()),
        "r2": round(float(r2_score(y, p)), 3), "mae": round(float(mae), 4),
        "r2_naive": round(float(r2_score(y, naive)), 3), "mae_naive": round(float(mae_naive), 4),
        "skill_vs_naive_pct": round(100 * (1 - mae / mae_naive), 1),
        "condition_accuracy": round(float(np.mean(np.array(cls_true) == np.array(cls_pred))), 3),
        "condition_accuracy_naive": round(float(np.mean(np.array(cls_true) == np.array(cls_naive))), 3),
    }
    # does the model react to rain? permutation importance on the test years
    from sklearn.inspection import permutation_importance
    pi = permutation_importance(m, df.loc[test, FEATURES], y, n_repeats=5, random_state=cfg["seed"])
    metrics["importance"] = {f: round(float(v), 4) for f, v in sorted(zip(FEATURES, pi.importances_mean),
                                                                      key=lambda t: -t[1])}
    (QC / "ndvi_ml_metrics.json").write_text(json.dumps(metrics, indent=1))

    # ---------------- final model on all years, then future seasons
    m = model().fit(df[FEATURES], df["contrast"])
    allbase = df.groupby("jessr_id")["contrast"].mean()
    ol, cl = load_module("12_yearly_outlook"), load_module("08_climate_2050")
    cm = pd.read_csv(PROCESSED / "cmip6_monthly.csv")
    wts = cl.month_weights(rain)
    cen = ol.centres(cfg)
    month = pd.to_datetime(rain["date"]).dt.month.to_numpy() - 1
    sites_f = sites.merge(smap, on="jessr_id")
    sites_f["baseline_contrast"] = sites_f["jessr_id"].map(allbase)
    sites_f = sites_f.dropna(subset=["baseline_contrast"])
    out = sites_f[["jessr_id"]].copy()
    main_sc = cfg["cmip6"]["main_scenario"]
    for sc in cfg["cmip6"]["scenarios"]:
        rt = ol.ratio_table(cm, cl, sc, None, wts)
        for yr in mc["forecast_years"]:
            r = rain.copy()
            r["rain_mm"] = rain["rain_mm"].to_numpy() * ol.year_factor(yr, rt, cen)[month]
            st = season_table(r, mc["season_months"], w["p_threshold_mm"]).dropna(subset=["rain_prev_season_mm"])
            X = add_runoff(sites_f.merge(st, on="series_id"), w["runoff_coef"])
            X["pred"] = m.predict(X[FEATURES])
            med = X.groupby("jessr_id")["pred"].median()          # typical season of that climate
            suf = "" if sc == main_sc else f"_{sc}"
            out[f"ndvi_contrast_ml_{yr}{suf}"] = out["jessr_id"].map(med).round(4)
            out[f"condition_ml_{yr}{suf}"] = out[f"ndvi_contrast_ml_{yr}{suf}"].map(lambda c: classify_contrast(c, cc))
    # today's contrast predicted by the same model under today's climate (reference for the change)
    st0 = season_table(rain, mc["season_months"], w["p_threshold_mm"]).dropna(subset=["rain_prev_season_mm"])
    X0 = add_runoff(sites_f.merge(st0, on="series_id"), w["runoff_coef"])
    X0["pred"] = m.predict(X0[FEATURES])
    out["ndvi_contrast_ml_today"] = out["jessr_id"].map(X0.groupby("jessr_id")["pred"].median()).round(4)
    out["condition_ml_today"] = out["ndvi_contrast_ml_today"].map(lambda c: classify_contrast(c, cc))
    out.to_csv(PROCESSED / "ndvi_ml_forecast.csv", index=False)
    decision("ML vegetation forecast (step 13): gradient boosting on 2018-2026 NDVI contrast vs season rain, "
             "runoff and terrain; validated on 2024-2026 unseen years; driven by CMIP6-scaled rain. Forecast "
             "condition uses contrast only (the NDVI trend itself is not forecast).")
    dist = {c: out[c].value_counts().to_dict() for c in out.columns if c.startswith("condition_ml_")}
    qc_report("13_ndvi_ml", out, [c for c in out.columns if c.startswith("ndvi_contrast_ml")],
              [json.dumps(metrics, indent=1), "forecast conditions: " + json.dumps(dist)])


if __name__ == "__main__":
    main()
