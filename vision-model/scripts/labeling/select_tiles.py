"""Rank the 1,260 high-res tiles by how likely they contain jessour / check dams and
select the ones to label.

Score = fraction of the tile that is a valley bottom (DEM lower than its ~600 m
surroundings) AND green (NDVI 2026 > 0.22), minus a penalty for built-up tiles.
Tiles containing an OSM waterway=dam are always included. A few low-score tiles
are added as background (negative) examples.

Usage: ../.venv/bin/python scripts/labeling/select_tiles.py [n_total=300] [n_background=30]
Output: dataset/labeling/selection.json
"""
import json
import random
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import transform_bounds
from rasterio.windows import from_bounds
from scipy.ndimage import uniform_filter
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[2]
DS = ROOT / "dataset"
N_TOTAL = int(sys.argv[1]) if len(sys.argv) > 1 else 300
N_BG = int(sys.argv[2]) if len(sys.argv) > 2 else 30

tiles = json.load(open(DS / "highres" / "tiles_index.geojson"))["features"]
dams = [shape(f["geometry"]) for f in json.load(open(DS / "osm" / "dams_reservoirs.geojson"))["features"]]
buildings = [shape(f["geometry"]).centroid for f in json.load(open(DS / "osm" / "buildings.geojson"))["features"]]

ndvi_src = rasterio.open(DS / "sentinel2" / "2026_spring" / "ndvi_median.tif")
ndvi = ndvi_src.read(1)
with rasterio.open(DS / "dem" / "copdem_glo30_utm.tif") as dem_src:
    dem = dem_src.read(1).astype("float32")
    dem_t = dem_src.transform
# Relative elevation: negative = lower than the ~600 m neighbourhood (valley bottom).
rel = dem - uniform_filter(dem, size=21)
# Resample relative elevation onto the 10 m NDVI grid (nearest).
rows = np.arange(ndvi.shape[0])
cols = np.arange(ndvi.shape[1])
xs = ndvi_src.transform.c + (cols + 0.5) * ndvi_src.transform.a
ys = ndvi_src.transform.f + (rows + 0.5) * ndvi_src.transform.e
ci = np.clip(((xs - dem_t.c) / dem_t.a).astype(int), 0, dem.shape[1] - 1)
ri = np.clip(((ys - dem_t.f) / dem_t.e).astype(int), 0, dem.shape[0] - 1)
rel10 = rel[np.ix_(ri, ci)]
target = (rel10 < -3) & (ndvi > 0.22)

rec = []
for f in tiles:
    p = f["properties"]
    poly = shape(f["geometry"])
    b = transform_bounds("EPSG:4326", ndvi_src.crs, *poly.bounds)
    win = from_bounds(*b, transform=ndvi_src.transform).round_offsets().round_lengths()
    r0, c0 = int(win.row_off), int(win.col_off)
    sub = target[max(r0, 0):r0 + int(win.height), max(c0, 0):c0 + int(win.width)]
    score = float(sub.mean()) if sub.size else 0.0
    n_build = sum(poly.contains(c) for c in buildings)
    has_dam = any(poly.intersects(d) for d in dams)
    score -= 0.002 * n_build
    rec.append({"file": p["file"], "score": round(score, 4), "buildings": n_build,
                "osm_dam": has_dam, "cloud_fraction": p["cloud_fraction"]})

rec = [r for r in rec if r["cloud_fraction"] < 0.3]
must = [r for r in rec if r["osm_dam"]]
rest = sorted((r for r in rec if not r["osm_dam"]), key=lambda r: -r["score"])
n_pos = N_TOTAL - N_BG - len(must)
positives = must + rest[:n_pos]
random.seed(42)
pool = [r for r in rest[len(rest) // 2:] if r["buildings"] < 5]
background = random.sample(pool, N_BG)
for r in positives:
    r["role"] = "candidate"
for r in background:
    r["role"] = "background"
sel = sorted(positives + background, key=lambda r: r["file"])
out = DS / "labeling"
out.mkdir(parents=True, exist_ok=True)
(out / "selection.json").write_text(json.dumps(sel, indent=1))
print(f"{len(sel)} tiles selected: {len(must)} with OSM dams, {n_pos} top-scored, {N_BG} background")
print("score range of candidates:", positives[-1]["score"], "to", positives[0]["score"] if not must else max(r['score'] for r in positives))


def reselect_with_trees(n_total=300, n_bg=30):
    """Second pass: rank by tree crowns (tree_score.py), keep tiles already labelled."""
    lb = DS / "labeling"
    trees = json.load(open(lb / "tree_counts.json"))
    done = json.load(open(lb / "done.json")) if (lb / "done.json").exists() else []
    by_file = {r["file"]: r for r in rec}
    for r in rec:
        r["crowns"] = trees[r["file"]]
        r["tree_score"] = r["crowns"] - 3 * r["buildings"]
    keep = [by_file[f] for f in done if f in by_file]
    for r in keep:
        r["role"] = "done_first_pass"
    must = [r for r in rec if r["osm_dam"] and r["file"] not in done]
    for r in must:
        r["role"] = "candidate"
    taken = {r["file"] for r in keep + must}
    ranked = sorted((r for r in rec if r["file"] not in taken), key=lambda r: -r["tree_score"])
    n_pos = n_total - n_bg - len(keep) - len(must)
    pos = ranked[:n_pos]
    for r in pos:
        r["role"] = "candidate"
    pool = [r for r in ranked[n_pos:] if r["crowns"] < 90 and r["buildings"] < 5]
    random.seed(7)
    bg = random.sample(pool, n_bg)
    for r in bg:
        r["role"] = "background"
    # Done tiles first (keeps batch numbering), then the rest by file name.
    rest = sorted(must + pos + bg, key=lambda r: r["file"])
    (lb / "selection.json").write_text(json.dumps(keep + rest, indent=1))
    print(f"{len(keep) + len(rest)} tiles: {len(keep)} done, {len(must)} OSM-dam, {len(pos)} by tree crowns "
          f"(>= {pos[-1]['crowns']} crowns), {len(bg)} background")


if len(sys.argv) > 3 and sys.argv[3] == "trees":
    reselect_with_trees(N_TOTAL, N_BG)
