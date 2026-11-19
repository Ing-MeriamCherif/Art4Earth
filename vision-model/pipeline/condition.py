"""Stage 3: condition of each jessr from Sentinel-2 NDVI, spring 2018 vs spring 2026.

Usage:  ../.venv/bin/python pipeline/condition.py [outputs/detections.geojson]
Writes  outputs/jessour_condition.geojson  (input + ndvi_2018, ndvi_2026, vigour_*, condition)

NDVI is read in the jessr box enlarged by 30 m (the terrace lies just upstream of the dike),
and summarised by its 75th percentile (the planted part of the terrace, not the bare dike).

The two years come from different processing baselines and different rainfall, so raw NDVI
is not compared directly. Each value becomes a *vigour*: its percentile rank among all pixels
of the zone that same spring (0.8 = greener than 80 % of the zone). A terrace that still holds
water stays greener than the surrounding arid land, whatever the year's absolute NDVI.

Rules (plan.md, stage 3), with T = vigour threshold and D = drop threshold:
  working    vigour_2026 >= T
  degrading  vigour_2026 <  T  and (vigour_2018 >= T or vigour_2018 - vigour_2026 >= D)
  abandoned  vigour low in both springs
T is calibrated on the 159 hand-labelled dikes (visibly planted terraces); --threshold to change.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import transform as warp_transform
from rasterio.windows import from_bounds

ROOT = Path(__file__).resolve().parents[1]
S2 = ROOT / "dataset" / "sentinel2"
OUT = ROOT / "outputs"
BUFFER_M = 30


def ndvi_stats(feats, year):
    with rasterio.open(S2 / f"{year}_spring" / "ndvi_median.tif") as src:
        ndvi = src.read(1)
        zone = np.sort(ndvi[np.isfinite(ndvi)])
        zone_median = float(np.median(zone))
        vals = []
        for f in feats:
            ring = f["properties"]["box_lonlat"]
            xs, ys = warp_transform("EPSG:4326", src.crs, [p[0] for p in ring], [p[1] for p in ring])
            win = from_bounds(min(xs) - BUFFER_M, min(ys) - BUFFER_M, max(xs) + BUFFER_M, max(ys) + BUFFER_M,
                              transform=src.transform).round_offsets().round_lengths()
            r0, c0 = max(int(win.row_off), 0), max(int(win.col_off), 0)
            sub = ndvi[r0:r0 + max(int(win.height), 1), c0:c0 + max(int(win.width), 1)]
            vals.append(float(np.nanpercentile(sub, 75)) if np.isfinite(sub).any() else np.nan)
    vals = np.array(vals)
    rank = np.where(np.isfinite(vals), np.searchsorted(zone, np.nan_to_num(vals)) / len(zone), np.nan)
    return vals, rank, zone_median


DROP = 0.15


def classify(v18, v26, t):
    if np.isnan(v26):
        return "unknown"
    if v26 >= t:
        return "working"
    if not np.isnan(v18) and (v18 >= t or v18 - v26 >= DROP):
        return "degrading"
    return "abandoned"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", nargs="?", default=str(OUT / "detections.geojson"))
    ap.add_argument("--threshold", type=float, default=0.75)
    a = ap.parse_args()
    gj = json.loads(Path(a.src).read_text())
    feats = gj["features"]
    n18, v18, m18 = ndvi_stats(feats, 2018)
    n26, v26, m26 = ndvi_stats(feats, 2026)
    for f, a18, a26, b18, b26 in zip(feats, n18, n26, v18, v26):
        f["properties"].update({"ndvi_2018": round(float(a18), 3), "ndvi_2026": round(float(a26), 3),
                                "vigour_2018": round(float(b18), 3), "vigour_2026": round(float(b26), 3),
                                "condition": classify(b18, b26, a.threshold)})
    gj.setdefault("metadata", {})["condition"] = {
        "threshold_vigour": a.threshold, "drop": DROP, "vigour": "percentile rank in zone, same spring", "zone_median_ndvi": {"2018": round(m18, 3), "2026": round(m26, 3)},
        "buffer_m": BUFFER_M, "stat": "p75"}
    (OUT / "jessour_condition.geojson").write_text(json.dumps(gj))
    counts = {c: sum(f["properties"]["condition"] == c for f in feats)
              for c in ("working", "degrading", "abandoned", "unknown")}
    print(f"zone median NDVI 2018 {m18:.3f} / 2026 {m26:.3f}")
    print("vigour 2018 p25/p50/p75:", np.round(np.nanpercentile(v18, [25, 50, 75]), 3),
          "| 2026:", np.round(np.nanpercentile(v26, [25, 50, 75]), 3))
    print(f"threshold {a.threshold}: {counts} -> outputs/jessour_condition.geojson")


if __name__ == "__main__":
    main()
