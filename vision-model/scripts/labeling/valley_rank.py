"""Re-rank tiles for labelling: count tree crowns that sit in valley bottoms
(DEM lower than its ~600 m neighbourhood), the typical jessour signature.
Tiles already labelled keep their place at the top of selection.json; the rest
follow best-first (not by file name), so labelling yield is highest early.

Usage: ../.venv/bin/python scripts/labeling/valley_rank.py
"""
import json
import math
from pathlib import Path

import cv2
import numpy as np
import rasterio
from rasterio.warp import transform as warp_transform
from scipy.ndimage import uniform_filter

ROOT = Path(__file__).resolve().parents[2]
DS = ROOT / "dataset"
LB = DS / "labeling"
idx = json.load(open(DS / "highres" / "tiles_index.geojson"))["features"]
done = json.load(open(LB / "done.json"))
old = {r["file"]: r for r in json.load(open(LB / "selection.json"))}

with rasterio.open(DS / "dem" / "copdem_glo30_utm.tif") as src:
    dem = src.read(1).astype("float32")
    inv = ~src.transform
    crs = src.crs
rel = dem - uniform_filter(dem, size=21)


def crowns(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    bg = cv2.medianBlur(gray, 41)
    dark = ((bg.astype(np.int16) - gray) > 35).astype(np.uint8)
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, _, stats, cents = cv2.connectedComponentsWithStats(dark, 8)
    keep = [i for i in range(1, n) if 25 <= stats[i][4] <= 400
            and 0.5 <= stats[i][2] / stats[i][3] <= 2 and stats[i][4] / (stats[i][2] * stats[i][3]) > 0.5]
    return cents[keep]


ranked = []
for f in idx:
    p = f["properties"]
    if p["file"] in done:
        continue
    c = crowns(cv2.imread(str(DS / "highres" / p["file"])))
    if len(c) == 0:
        ranked.append({"file": p["file"], "valley_crowns": 0})
        continue
    X = p["origin_x"] + c[:, 0] * p["pixel_size"]
    Y = p["origin_y"] - c[:, 1] * p["pixel_size"]
    xs, ys = warp_transform("EPSG:3857", crs, X.tolist(), Y.tolist())
    cols, rows = inv * (np.array(xs), np.array(ys))
    rows = np.clip(rows.astype(int), 0, dem.shape[0] - 1)
    cols = np.clip(cols.astype(int), 0, dem.shape[1] - 1)
    ranked.append({"file": p["file"], "valley_crowns": int(np.sum(rel[rows, cols] < -3))})

ranked.sort(key=lambda r: -r["valley_crowns"])
for r in ranked:
    o = old.get(r["file"], {})
    r.update({"role": "candidate", "osm_dam": o.get("osm_dam", False)})
head = [dict(old[f], role=old[f].get("role", "done")) for f in done]
(LB / "selection.json").write_text(json.dumps(head + ranked, indent=1))
v = [r["valley_crowns"] for r in ranked]
print(f"{len(head)} done + {len(ranked)} ranked; valley crowns top10 {v[:10]}, #200 {v[199]}, #400 {v[399]}")
