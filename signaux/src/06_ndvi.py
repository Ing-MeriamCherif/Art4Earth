"""Step 6: NDVI signals and condition (green / orange / red) per jessr.

ndvi_trend      Sen's slope of terrace NDVI (per year)
ndvi_contrast   mean(terrace − ring) over the last `last_years` valid years
contrast_trend  Sen's slope of (terrace − ring)
condition       green / orange / red from thresholds in config.yaml
early_warning   green AND ndvi_trend < 0 AND contrast_trend < 0

Out: data/processed/ndvi_signals.csv
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd
import pymannkendall as mk

from common import PROCESSED, load_config, qc_report


def fill_single_gaps(s: pd.Series) -> pd.Series:
    """Linear interpolation of isolated missing years only (not runs of 2+)."""
    s = s.copy()
    isna = s.isna()
    single = isna & ~isna.shift(1, fill_value=False) & ~isna.shift(-1, fill_value=False)
    single &= s.notna().shift(1, fill_value=False) & s.notna().shift(-1, fill_value=False)
    interp = s.interpolate(limit_area="inside")
    s[single] = interp[single]
    return s


def sen(v: np.ndarray) -> float:
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    if len(v) < 3:
        return np.nan
    return float(mk.sens_slope(v).slope)


def classify(contrast: float, trend: float, c: dict, terrace: float = np.nan) -> str | None:
    """red: not greener than its surroundings AND (if red_max_terrace is set) nearly bare in absolute
    terms; in olive plains the surroundings are orchard too, so contrast alone calls working terraces red."""
    if not np.isfinite(contrast):
        return None
    bare = True if ("red_max_terrace" not in c or not np.isfinite(terrace)) else terrace < c["red_max_terrace"]
    if contrast < c["red_max_contrast"] and bare:
        return "red"
    if contrast >= c["green_min_contrast"] and np.isfinite(trend) and trend >= c["green_min_trend"]:
        return "green"
    return "orange"


def signals(ndvi: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    n = cfg["ndvi"]
    years = list(range(n["years"][0], n["years"][-1] + 1))
    rows = []
    for jid, g in ndvi.groupby("jessr_id"):
        g = g.set_index("year").reindex(years)
        t = fill_single_gaps(g["ndvi_terrace"])
        r = fill_single_gaps(g["ndvi_ring"])
        d = t - r
        valid = int((t.notna() & r.notna()).sum())
        rec = {"jessr_id": jid, "ndvi_valid_years": valid, "ndvi_valid": valid >= n["min_valid_years"],
               "ndvi_terrace_last": t.dropna().iloc[-1] if t.notna().any() else np.nan}
        if rec["ndvi_valid"]:
            rec["ndvi_trend"] = sen(t.to_numpy())
            rec["ndvi_contrast"] = float(d.dropna().iloc[-n["last_years"]:].mean())
            rec["contrast_trend"] = sen(d.to_numpy())
            rec["ndvi_terrace_recent"] = float(t.dropna().iloc[-n["last_years"]:].mean())
            rec["condition"] = classify(rec["ndvi_contrast"], rec["ndvi_trend"], n["condition"],
                                        rec["ndvi_terrace_recent"])
            rec["early_warning"] = bool(rec["condition"] == "green" and rec["ndvi_trend"] < 0
                                        and rec["contrast_trend"] < 0)
        else:
            rec.update(ndvi_trend=np.nan, ndvi_contrast=np.nan, contrast_trend=np.nan, ndvi_terrace_recent=np.nan,
                       condition=None, early_warning=False)
        rows.append(rec)
    return pd.DataFrame(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    args = ap.parse_args()
    cfg = load_config(args.config)
    ndvi = pd.read_csv(PROCESSED / "ndvi_yearly.csv")
    out = signals(ndvi, cfg)
    num = ["ndvi_trend", "ndvi_contrast", "contrast_trend", "ndvi_terrace_last"]
    out[num] = out[num].round(5)
    out.to_csv(PROCESSED / "ndvi_signals.csv", index=False)
    dist = out["condition"].fillna("none").value_counts().to_dict()
    ex = out.dropna(subset=["condition"]).sample(min(10, out["condition"].notna().sum()),
                                                 random_state=cfg["seed"])
    qc_report("06_ndvi", out, ["ndvi_valid", "ndvi_trend", "ndvi_contrast", "contrast_trend",
                               "condition", "early_warning"],
              [f"condition distribution: {dist}",
               f"early warnings: {int(out['early_warning'].sum())}",
               f"thresholds: {cfg['ndvi']['condition']}",
               "10 examples to tune thresholds:\n" + ex[["jessr_id", "ndvi_terrace_last", "ndvi_contrast",
                                                         "ndvi_trend", "contrast_trend", "condition"]].to_string(index=False)])


if __name__ == "__main__":
    main()
