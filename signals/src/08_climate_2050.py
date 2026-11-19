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

from common import INTERIM, PROCESSED, QC, load_config, load_module, qc_report, rain_daily_path


def deltas(cm: pd.DataFrame) -> pd.DataFrame:
    """Median-over-models monthly ratio future / hist, per scenario."""
    p = cm.pivot_table(index=["model", "scenario", "month"], columns="period", values="pr_mm").reset_index()
    # a month with ~0 mm in the historical run gives an unstable ratio: use 1 (no change)
    p["ratio"] = np.where(p["hist"] > 0.5, p["future"] / p["hist"].where(p["hist"] > 0.5), 1.0)
    d = p.groupby(["scenario", "month"])["ratio"].median().reset_index(name="delta")
    d["n_models"] = p.groupby(["scenario", "month"])["ratio"].count().values
    return d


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
    d = deltas(cm)
    d.round(4).to_csv(QC / "cmip6_delta.csv", index=False)
    rain = pd.read_csv(rain_daily_path())
    cat = pd.DataFrame(gpd.read_file(INTERIM / "catchments.geojson").drop(columns="geometry"))
    out = pd.DataFrame({"jessr_id": sorted(rain["jessr_id"].unique())})
    extra = []
    main_sc = cfg["cmip6"]["main_scenario"]
    for sc in cfg["cmip6"]["scenarios"]:
        dm = d[d["scenario"] == sc].set_index("month")["delta"]
        if dm.empty:
            continue
        res = wm.run(apply_delta(rain, dm), cat, cfg, args.n_boot).set_index("jessr_id")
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
