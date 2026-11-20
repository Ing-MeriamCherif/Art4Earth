"""Step 3: validate CHIRPS against Ministry of Agriculture rain gauges (agridata.tn, CC-BY).

Gauges are used ONLY to validate. Southern stations kept (name match, case/accent-insensitive),
months with > 20 % missing days dropped. CHIRPS extracted at each station location, compared
monthly and annually (Pearson r, bias ratio CHIRPS/gauge, MAE). If the mean bias ratio is
outside [0.85, 1.15], a monthly correction ratio is applied and rain_daily_corrected.csv is written.

If the CSV is missing, has no southern station or no coordinates: says so and continues with raw CHIRPS.
"""
from __future__ import annotations

import argparse
import sys
import unicodedata

import numpy as np
import pandas as pd

from common import CHARTS, PROCESSED, QC, RAW, decision, load_config, load_module, log, qc_report, resolve, use_gee


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return " ".join(s.replace("-", " ").replace("_", " ").split())


def find_col(df: pd.DataFrame, *cands: str) -> str | None:
    cols = {norm(c): c for c in df.columns}
    for c in cands:
        for k, v in cols.items():
            if c in k:
                return v
    return None


def load_gauges(path) -> pd.DataFrame:
    """Return long table: station, date, rain_mm, lat, lon (lat/lon may be NaN)."""
    raw = pd.read_csv(path, sep=None, engine="python", encoding_errors="replace")
    st = find_col(raw, "station", "poste", "nom")
    dt = find_col(raw, "date", "jour")
    val = find_col(raw, "pluv", "precip", "valeur", "value", "rain", "mm", "quantite")
    lat = find_col(raw, "lat")
    lon = find_col(raw, "lon", "lng")
    if not (st and dt and val):
        raise ValueError(f"cannot identify station/date/value columns in {list(raw.columns)}")
    g = pd.DataFrame({"station": raw[st].astype(str),
                      "date": pd.to_datetime(raw[dt], errors="coerce", dayfirst=True),
                      "rain_mm": pd.to_numeric(raw[val].astype(str).str.replace(",", "."), errors="coerce"),
                      "lat": pd.to_numeric(raw[lat], errors="coerce") if lat else np.nan,
                      "lon": pd.to_numeric(raw[lon], errors="coerce") if lon else np.nan})
    g = g.dropna(subset=["date", "rain_mm"])
    return g[(g["rain_mm"] >= 0) & (g["rain_mm"] != -999)]


def monthly_clean(g: pd.DataFrame, max_missing: float) -> pd.DataFrame:
    g = g.copy()
    g["ym"] = g["date"].dt.to_period("M")
    m = g.groupby(["station", "ym"]).agg(rain_mm=("rain_mm", "sum"), n=("rain_mm", "count")).reset_index()
    m["days"] = m["ym"].dt.days_in_month
    return m[m["n"] >= (1 - max_missing) * m["days"]].drop(columns=["n", "days"])


def stats_pair(a: pd.Series, b: pd.Series) -> dict:
    ok = a.notna() & b.notna()
    a, b = a[ok], b[ok]
    if len(a) < 3 or b.sum() == 0:
        return {"r": np.nan, "bias": np.nan, "mae": np.nan, "n": len(a)}
    return {"r": float(np.corrcoef(a, b)[0, 1]), "bias": float(a.sum() / b.sum()),
            "mae": float((a - b).abs().mean()), "n": len(a)}


def finish(msg: str, extra=None):
    print(msg)
    decision(msg)
    corr = PROCESSED / "rain_daily_corrected.csv"
    if corr.exists():
        corr.unlink()
    qc_report("03_validate_rain", None, None, [msg] + (extra or []))
    sys.exit(0)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    args = ap.parse_args()
    cfg = load_config(args.config)
    gc = cfg["gauges"]
    path = resolve(gc["file"])
    if not path.exists():
        finish(f"Rain validation skipped: gauge file {gc['file']} not found (agridata.tn returned HTTP 403 "
               f"to scripted download). Place pluviometrie.csv in signals/data/raw/; raw CHIRPS used.")
    try:
        g = load_gauges(path)
    except Exception as exc:  # noqa: BLE001
        finish(f"Rain validation skipped: could not parse gauge file ({exc}); raw CHIRPS used.")
    south = [norm(s) for s in gc["southern"]]
    g["station_n"] = g["station"].map(norm)
    g = g[g["station_n"].map(lambda s: any(k in s for k in south))]
    if g.empty:
        finish("Rain validation skipped: no southern station in the gauge file; raw CHIRPS used.")
    coords = g.groupby("station")[["lat", "lon"]].first()
    no_xy = coords[coords.isna().any(axis=1)].index.tolist()
    if no_xy:
        decision(f"Gauge stations without coordinates skipped in validation: {no_xy}")
    coords = coords.dropna()
    if coords.empty:
        finish("Rain validation skipped: southern stations have no coordinates; raw CHIRPS used.")

    m_g = monthly_clean(g, gc["max_missing_month"])
    ex = load_module("02_extract_gee")
    start = max(g["date"].min(), pd.Timestamp("1981-01-01")).strftime("%Y-%m-%d")
    end = g["date"].max().strftime("%Y-%m-%d")
    cache = RAW / "chirps_cells"
    cache.mkdir(exist_ok=True)
    rows, pairs = [], []
    for stn, (lat, lon) in coords.iterrows():
        if use_gee(cfg):
            log.warning("GEE station extraction not implemented; using ClimateSERV for %s", stn)
        s = ex.climateserv_series(cfg, lon, lat, start, end, cache)
        cm = s.groupby(s.index.to_period("M")).sum().rename("chirps_mm")
        mg = m_g[m_g["station"] == stn].set_index("ym")["rain_mm"].rename("gauge_mm")
        j = pd.concat([cm, mg], axis=1, join="inner")
        if j.empty:
            continue
        j["station"] = stn
        pairs.append(j.reset_index(names="ym"))
        ann = j.groupby(j.index.year)[["chirps_mm", "gauge_mm"]].sum()
        mo, an = stats_pair(j["chirps_mm"], j["gauge_mm"]), stats_pair(ann["chirps_mm"], ann["gauge_mm"])
        rows.append({"station": stn, "lat": lat, "lon": lon, "n_months": mo["n"], "r_monthly": mo["r"],
                     "bias_monthly": mo["bias"], "mae_monthly_mm": mo["mae"], "n_years": an["n"],
                     "r_annual": an["r"], "bias_annual": an["bias"], "mae_annual_mm": an["mae"]})
    if not rows:
        finish("Rain validation skipped: no overlap between gauges and CHIRPS; raw CHIRPS used.")
    res = pd.DataFrame(rows)
    res.round(3).to_csv(QC / "rain_validation.csv", index=False)
    allp = pd.concat(pairs)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(5, 5))
    for stn, j in allp.groupby("station"):
        ax.scatter(j["gauge_mm"], j["chirps_mm"], s=8, alpha=0.5, label=stn)
    lim = float(np.nanmax(allp[["gauge_mm", "chirps_mm"]].to_numpy())) * 1.05
    ax.plot([0, lim], [0, lim], "k--", lw=1)
    ax.set(xlabel="gauge monthly rain (mm)", ylabel="CHIRPS monthly rain (mm)", title="CHIRPS vs gauges")
    ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(CHARTS / "chirps_vs_gauge.png", dpi=150)
    plt.close(fig)

    best = res.sort_values("n_months", ascending=False).iloc[0]
    sentence = f"CHIRPS vs {best['station']}: r = {best['r_monthly']:.2f}, bias = {best['bias_monthly']:.2f}"
    print(sentence)
    (PROCESSED / "rain_validation_sentence.txt").write_text(sentence + "\n")
    bias = res["bias_monthly"].mean()
    lo, hi = gc["bias_ok"]
    corr_path = PROCESSED / "rain_daily_corrected.csv"
    if lo <= bias <= hi:
        if corr_path.exists():
            corr_path.unlink()
        msg = f"CHIRPS kept uncorrected: mean bias ratio {bias:.2f} within [{lo}, {hi}]."
    else:
        allp["month"] = allp["ym"].dt.month
        ratio = (allp.groupby("month")["gauge_mm"].sum() /
                 allp.groupby("month")["chirps_mm"].sum().replace(0, np.nan)).fillna(1.0).clip(0.2, 5)
        rain = pd.read_csv(PROCESSED / "rain_daily.csv")      # series_id,date,rain_mm
        rain["rain_mm"] = (rain["rain_mm"] * pd.to_datetime(rain["date"]).dt.month.map(ratio)).round(3)
        rain.to_csv(corr_path, index=False)
        msg = (f"CHIRPS corrected with a monthly gauge/CHIRPS ratio (mean bias {bias:.2f} outside "
               f"[{lo}, {hi}]); later steps use rain_daily_corrected.csv.")
    decision(msg)
    qc_report("03_validate_rain", res, None, [sentence, msg])


if __name__ == "__main__":
    main()
