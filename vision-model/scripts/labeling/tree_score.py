"""Count tree crowns (round dark blobs on light soil) in every high-res tile.
Cultivated terraces behind jessour show up as many isolated tree crowns.

Usage: ../.venv/bin/python scripts/labeling/tree_score.py
Output: dataset/labeling/tree_counts.json  {tile_file: n_crowns}
"""
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
TILES = ROOT / "dataset" / "highres"
idx = json.load(open(TILES / "tiles_index.geojson"))["features"]

counts = {}
for f in idx:
    name = f["properties"]["file"]
    img = cv2.imread(str(TILES / name))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # Dark relative to the local background (soil), so shading on slopes matters less.
    bg = cv2.medianBlur(gray, 41)
    dark = ((bg.astype(np.int16) - gray) > 35).astype(np.uint8)
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(dark, 8)
    crowns = 0
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        # Olive crown at 0.5 m: ~3-10 m wide -> 6-20 px, roughly round and filled.
        if 25 <= area <= 400 and 0.5 <= w / h <= 2 and area / (w * h) > 0.5:
            crowns += 1
    counts[name] = crowns
(ROOT / "dataset" / "labeling" / "tree_counts.json").write_text(json.dumps(counts))
vals = np.array(list(counts.values()))
print(f"crowns per tile: median {np.median(vals):.0f}, p90 {np.percentile(vals, 90):.0f}, max {vals.max()}")
