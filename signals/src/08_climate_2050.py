"""Step 8: 2050 water signals by the delta method on CMIP6.

delta[scenario, month] = median over models of (pr_future / pr_hist).
Each historical day of rain is multiplied by delta[month], then the water model run()
is called again. SSP2-4.5 is the main case, SSP5-8.5 the worst case (`_ssp585` suffix).
Out: data/processed/climate_2050.csv, outputs/qc/cmip6_delta.csv
"""
from __future__ import annotations

import argparse

import geopandas as gpd
import numpy as np
import pandas as pd

from common import INTERIM, PROCESSED, QC, decision, load_config, load_module, load_rain, qc_report


def model_ratios(cm: pd.DataFrame, period: str = "future") -> pd.DataFrame:
    """Per model, scenario, month: ratio period / hist (1 where the historical month is ~dry)."""
    p = cm.pivot_table(index=["model", "scenario", "month"], columns="period", values="pr_mm").reset_index()
    p = p.dropna(subset=["hist", period])
    p["ratio"] = np.where(p["hist"] > 0.5, p[period] / p["hist"].where(p["hist"] > 0.5), 1.0)
    return p[["model", "scenario", "month", "ratio"]]


def deltas(cm: pd.DataFrame, period: str = "future", weights: np.ndarray | None = None) -> pd.DataFrame:
    """Monthly factor period / hist per scenario: median over models per month.

    With `weights` (observed rain per calendar month), the 12 medians are rescaled so their
    rain-weighted annual change equals the median of the models' annual changes. Without it, a
    month-by-month median picks the driest model in each month and overstates the annual change.
    """
    p = model_ratios(cm, period)
    d = p.groupby(["scenario", "month"])["ratio"].median().reset_index(name="delta")
    d["n_models"] = p.groupby(["scenario", "month"])["ratio"].count().values
    d["delta_raw"] = d["delta"]
    if weights is not None:
        w = np.asarray(weights, float) / np.sum(weights)
        for sc, g in d.groupby("scenario"):
            per_model = p[p["scenario"] == sc].pivot(index="model", columns="month", values="ratio")
            target = float(np.median(per_model.to_numpy() @ w))
            med = g.sort_values("month")["delta"].to_numpy()
            d.loc[g.index, "delta"] = g["delta"] * target / float(med @ w)
    return d


def month_weights(rain: pd.DataFrame) -> np.ndarray:
    """Share of observed rain falling in each calendar month (Jan..Dec)."""
    m = pd.to_datetime(rain["date"]).dt.month
    return rain.groupby(m)["rain_mm"].sum().reindex(range(1, 13), fill_value=0).to_numpy()


def apply_delta(rain: pd.DataFrame, delta_month: pd.Series) -> pd.DataFrame:
    r = rain.copy()
    m = pd.to_datetime(r["date"]).dt.month
    r["rain_mm"] = r["rain_mm"] * m.map(delta_month).fillna(1.0).to_numpy()
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    ap.add_argument("--n-boot", type=int)
    args = ap.parse_args()
    cfg = load_config(args.config)
    wm = load_module("04_water_model")
    cm = pd.read_csv(PROCESSED / "cmip6_monthly.csv")
    rain, smap = load_rain()
    d = deltas(cm, "future", month_weights(rain))
    d.round(4).to_csv(QC / "cmip6_delta.csv", index=False)
    decision("2050 delta: per-month median over models, rescaled so the annual change equals the median "
             "model's annual change (a plain month-by-month median gave -20.5 % instead of -11 % for "
             "SSP2-4.5, because it picks the driest model in each month).")
    cat = pd.DataFrame(gpd.read_file(INTERIM / "catchments.geojson").drop(columns="geometry"))
    out = pd.DataFrame({"jessr_id": sorted(smap["jessr_id"].unique())})
    extra = []
    main_sc = cfg["cmip6"]["main_scenario"]
    for sc in cfg["cmip6"]["scenarios"]:
        dm = d[d["scenario"] == sc].set_index("month")["delta"]
        if dm.empty:
            continue
        res = wm.run(apply_delta(rain, dm), cat, cfg, args.n_boot, smap).set_index("jessr_id")
        suf = "" if sc == main_sc else f"_{sc}"
        out[f"runoff_p80_2050_m3{suf}"] = out["jessr_id"].map(res["runoff_p80_m3"])
        out[f"reliability_2050_pct{suf}"] = out["jessr_id"].map(res["reliability_pct"])
        out[f"years_out_of_10_2050{suf}"] = out["jessr_id"].map(res["years_out_of_10"])
        ann = (rain.groupby(pd.to_datetime(rain["date"]).dt.month)["rain_mm"].sum() * dm).sum() / \
            rain.groupby(pd.to_datetime(rain["date"]).dt.month)["rain_mm"].sum().sum()
        extra.append(f"{sc}: annual rain change ≈ {100 * (ann - 1):+.1f}% (rain-weighted delta), "
                     f"monthly delta {dm.min():.2f}–{dm.max():.2f}, models/month {d[d.scenario == sc].n_models.min()}")
    out.round(2).to_csv(PROCESSED / "climate_2050.csv", index=False)
    qc_report("08_climate_2050", out, list(out.columns[1:]), extra)


if __name__ == "__main__":
    main()
