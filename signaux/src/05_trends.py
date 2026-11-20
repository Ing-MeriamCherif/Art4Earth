"""Step 5: rainfall trends per jessr (Sen's slope + Mann-Kendall) over hydrological years.

Out: data/processed/trends.csv (rain_trend_mm_decade, rain_trend_p, rain_trend_signif,
heavy10_trend_days_decade, heavy20_trend_days_decade) + data/processed/rain_yearly.csv
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd
import pymannkendall as mk

from common import PROCESSED, hydro_year, load_config, load_rain, qc_report


def yearly_indices(rain: pd.DataFrame, heavy: list[int], start_month: int) -> pd.DataFrame:
    key = "series_id" if "series_id" in rain else "jessr_id"
    df = rain.copy()
    df["hy"] = hydro_year(df["date"], start_month)
    agg = {"rain_mm": ("rain_mm", "sum"), "n_days": ("rain_mm", "count")}
    for h in heavy:
        df[f"d{h}"] = (df["rain_mm"] > h).astype(int)
        agg[f"days_gt{h}"] = (f"d{h}", "sum")
    y = df.groupby([key, "hy"]).agg(**agg).reset_index()
    return y[y["n_days"] >= 365].drop(columns="n_days")


def sen_mk(values: np.ndarray):
    """Sen's slope (per year) and Mann-Kendall p-value; NaN if too short or constant."""
    v = np.asarray(values, float)
    if len(v) < 8 or np.ptp(v) == 0:
        return 0.0 if len(v) >= 8 else np.nan, 1.0 if len(v) >= 8 else np.nan
    r = mk.original_test(v)
    return float(r.slope), float(r.p)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    args = ap.parse_args()
    cfg = load_config(args.config)
    heavy = cfg["trends"]["heavy_mm"]
    rain, smap = load_rain()
    y = yearly_indices(rain, heavy, cfg["hydro_year_start_month"])
    y.to_csv(PROCESSED / "rain_yearly.csv", index=False)      # per series_id
    rows = []
    for jid, g in y.groupby("series_id"):
        g = g.sort_values("hy")
        s, p = sen_mk(g["rain_mm"].to_numpy())
        rec = {"jessr_id": jid, "rain_trend_mm_decade": s * 10, "rain_trend_p": p,
               "rain_trend_signif": bool(p < cfg["trends"]["alpha"]) if np.isfinite(p) else False}
        for h in heavy:
            sh, _ = sen_mk(g[f"days_gt{h}"].to_numpy())
            rec[f"heavy{h}_trend_days_decade"] = sh * 10
        rows.append(rec)
    per_series = pd.DataFrame(rows).rename(columns={"jessr_id": "series_id"})
    out = smap.merge(per_series, on="series_id").drop(columns="series_id").round(4)
    out.to_csv(PROCESSED / "trends.csv", index=False)
    qc_report("05_trends", out, list(out.columns[1:]),
              [f"years per series: {y.groupby('series_id').size().min()}–{y.groupby('series_id').size().max()}",
               f"significant rain trends: {out['rain_trend_signif'].mean():.1%}"])


if __name__ == "__main__":
    main()
