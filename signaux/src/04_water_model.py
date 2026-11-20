"""Step 4: water model. Yearly runoff per jessr, P50 / P80 and reliability.

Daily runoff (m³) = runoff_coef × max(rain − p_threshold_mm, 0) / 1000 × catchment_area_m2.
Summed per hydrological year (Sep–Aug). The yearly volumes are fitted with a mixed Gamma
distribution: a point mass at 0 (dry years, share p0) + a Gamma on the positive years.
  P50  = volume exceeded in 5 years out of 10  (F⁻¹(0.5))
  P80  = volume exceeded in 8 years out of 10  (F⁻¹(0.2))   -> P80 ≤ P50
  reliability = P(V ≥ need) = (1 − p0) × (1 − G(need))
Bootstrap over years (n_boot, seed) gives 95 % intervals for P80 and reliability.

Importable: `run(rain_df, catchments_df, cfg)` is reused by step 8.
In: rain_daily(_corrected).csv (jessr_id,date,rain_mm), catchments (jessr_id,
    catchment_area_m2, optional need_m3). Out: data/processed/forecast_water.csv
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd
from scipy import stats

from common import INTERIM, PROCESSED, hydro_year, load_config, load_rain, log, qc_report, rain_daily_path

OUT_COLS = ["jessr_id", "n_years", "rain_mean_mm", "runoff_mean_m3", "runoff_p50_m3", "runoff_p80_m3",
            "runoff_p80_low_m3", "runoff_p80_high_m3", "need_m3", "reliability_pct",
            "reliability_low_pct", "reliability_high_pct", "reliability_empirical_pct",
            "years_out_of_10", "dry_year_share", "gamma_shape", "gamma_scale",
            "param_threshold_mm", "param_runoff_coef"]


def yearly_runoff(rain: pd.DataFrame, area: pd.Series, threshold: float, coef: float,
                  start_month: int) -> pd.DataFrame:
    """Per jessr and hydrological year: rain_mm and runoff_m3. Only complete years are kept."""
    key = "series_id" if "series_id" in rain else "jessr_id"
    df = rain.copy()
    df["date"] = pd.to_datetime(df["date"])
    df["hy"] = hydro_year(df["date"], start_month)
    df["excess"] = (df["rain_mm"] - threshold).clip(lower=0)
    g = df.groupby([key, "hy"]).agg(rain_mm=("rain_mm", "sum"), excess_mm=("excess", "sum"),
                                    n_days=("rain_mm", "count"))
    g = g[g["n_days"] >= 365].reset_index()
    g["runoff_m3"] = coef * g["excess_mm"] / 1000.0 * g[key].map(area)
    return g


def fit_mixed_gamma(v: np.ndarray):
    """p0 (share of zero years) and Gamma(shape, scale) on positive values (loc = 0)."""
    v = np.asarray(v, float)
    pos = v[v > 0]
    p0 = 1 - len(pos) / len(v)
    if len(pos) >= 3 and np.ptp(pos) > 0:
        shape, _, scale = stats.gamma.fit(pos, floc=0)
    elif len(pos) >= 1:   # too few positives: moment estimate with shape 1 (exponential)
        shape, scale = 1.0, float(pos.mean())
    else:
        shape, scale = np.nan, np.nan
    return p0, shape, scale


def mixed_quantile(q: float, p0: float, shape: float, scale: float) -> float:
    """Inverse CDF of the mixed distribution: F(v) = p0 + (1 − p0) G(v)."""
    if q <= p0 or np.isnan(shape):
        return 0.0
    return float(stats.gamma.ppf((q - p0) / (1 - p0), shape, scale=scale))


def mixed_reliability(need: float, p0: float, shape: float, scale: float) -> float:
    if np.isnan(shape):
        return 0.0
    if need <= 0:
        return 1.0
    return float((1 - p0) * stats.gamma.sf(need, shape, scale=scale))


def boot_params(u: np.ndarray, n_boot: int, rng: np.random.Generator):
    """Bootstrap the mixed Gamma on one yearly series: arrays p0, shape, scale (length n_boot)."""
    out = np.empty((n_boot, 3))
    for i in range(n_boot):
        out[i] = fit_mixed_gamma(rng.choice(u, size=len(u), replace=True))
    return out[:, 0], out[:, 1], out[:, 2]


def reliability_vec(x, p0, shape, scale):
    """Vectorised mixed_reliability: P(V >= x) for arrays of parameters."""
    with np.errstate(invalid="ignore"):
        r = (1 - p0) * stats.gamma.sf(x, shape, scale=scale)
    r = np.where(np.isnan(shape), 0.0, r)
    return np.where(np.asarray(x) <= 0, 1.0, r)


def run(rain: pd.DataFrame, catchments: pd.DataFrame, cfg: dict, n_boot: int | None = None,
        smap: pd.DataFrame | None = None) -> pd.DataFrame:
    """Water signals for every jessr.

    Runoff is proportional to catchment area, so the mixed Gamma is fitted (and bootstrapped)
    once per distinct rain series on the runoff per m² (u), then scaled by each area. The Gamma
    MLE with loc = 0 is scale-equivariant, so this equals fitting each jessr's volumes directly.
    """
    w = cfg["water"]
    n_boot = w["n_boot"] if n_boot is None else n_boot
    cat = catchments.set_index("jessr_id")
    need = (cat["need_m3"] if "need_m3" in cat else pd.Series(np.nan, cat.index)).fillna(w["need_m3_default"])
    area = cat["catchment_area_m2"].astype(float)
    key = "series_id" if "series_id" in rain else "jessr_id"
    if key == "jessr_id":
        smap = pd.DataFrame({"jessr_id": rain["jessr_id"].unique(), "series_id": rain["jessr_id"].unique()})
        rain = rain.rename(columns={"jessr_id": "series_id"})
    elif smap is None:
        raise ValueError("rain keyed by series_id needs the jessr -> series map (smap)")
    smap = smap[smap["jessr_id"].isin(cat.index)]
    yr = yearly_runoff(rain, pd.Series(1.0, index=rain["series_id"].unique()), w["p_threshold_mm"],
                       w["runoff_coef"], cfg["hydro_year_start_month"])   # runoff_m3 here = m³ per m²
    rng = np.random.default_rng(cfg["seed"])
    wide = yr.pivot(index="series_id", columns="hy", values="runoff_m3").dropna()
    rain_mean_s = yr.groupby("series_id")["rain_mm"].mean()
    rain_mean = smap.set_index("jessr_id")["series_id"].map(rain_mean_s)
    by_series = smap.groupby("series_id")["jessr_id"].apply(list)
    rows = []
    for sid in wide.index:
        if sid not in by_series:
            continue
        ids = pd.Index(by_series[sid])
        u = wide.loc[sid].to_numpy()
        p0, k, th = fit_mixed_gamma(u)
        q50, q80 = mixed_quantile(0.5, p0, k, th), mixed_quantile(0.2, p0, k, th)
        if n_boot > 0:
            bp0, bk, bth = boot_params(u, n_boot, rng)
            bq80 = np.array([mixed_quantile(0.2, a, b, c) for a, b, c in zip(bp0, bk, bth)])
        for jid in sorted(ids):
            A, nd = area[jid], float(need[jid])
            x = nd / A if A > 0 else np.inf
            v = u * A
            r = {"jessr_id": jid, "n_years": len(u), "rain_mean_mm": rain_mean[jid], "need_m3": nd,
                 "runoff_mean_m3": float(v.mean()), "runoff_p50_m3": q50 * A, "runoff_p80_m3": q80 * A,
                 "reliability_pct": 100 * float(reliability_vec(x, p0, k, th)),
                 "reliability_empirical_pct": 100 * float(np.mean(v >= nd)),
                 "dry_year_share": p0, "gamma_shape": k, "gamma_scale": th * A}
            if n_boot > 0:
                br = reliability_vec(x, bp0, bk, bth)
                r.update(runoff_p80_low_m3=float(np.percentile(bq80, 2.5)) * A,
                         runoff_p80_high_m3=float(np.percentile(bq80, 97.5)) * A,
                         reliability_low_pct=100 * float(np.percentile(br, 2.5)),
                         reliability_high_pct=100 * float(np.percentile(br, 97.5)))
            else:
                r.update(runoff_p80_low_m3=np.nan, runoff_p80_high_m3=np.nan,
                         reliability_low_pct=np.nan, reliability_high_pct=np.nan)
            rows.append(r)
    out = pd.DataFrame(rows)
    if out.empty:
        return pd.DataFrame(columns=OUT_COLS)
    out = out.sort_values("jessr_id").reset_index(drop=True)
    out["years_out_of_10"] = (out["reliability_pct"] / 10).round().astype(int)
    out["param_threshold_mm"] = w["p_threshold_mm"]
    out["param_runoff_coef"] = w["runoff_coef"]
    return out[OUT_COLS]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    ap.add_argument("--n-boot", type=int)
    args = ap.parse_args()
    cfg = load_config(args.config)
    import geopandas as gpd
    rp = rain_daily_path()
    log.info("rain input: %s", rp.name)
    rain, smap = load_rain()
    cat = pd.DataFrame(gpd.read_file(INTERIM / "catchments.geojson").drop(columns="geometry"))
    out = run(rain, cat, cfg, args.n_boot, smap)
    num = out.select_dtypes("number").columns
    out[num] = out[num].round(4)
    out.to_csv(PROCESSED / "forecast_water.csv", index=False)
    diff = (out["reliability_pct"] - out["reliability_empirical_pct"]).abs()
    qc_report("04_water_model", out, ["n_years", "rain_mean_mm", "runoff_mean_m3", "runoff_p50_m3",
                                      "runoff_p80_m3", "reliability_pct", "reliability_empirical_pct",
                                      "dry_year_share", "years_out_of_10"],
              [f"rain input: {rp.name}",
               f"P80 <= P50 everywhere: {(out['runoff_p80_m3'] <= out['runoff_p50_m3'] + 1e-9).all()}",
               f"|fitted - empirical reliability| < 15 pts: {(diff < 15).mean():.1%} of jessr"])


if __name__ == "__main__":
    main()
