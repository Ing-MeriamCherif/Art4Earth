"""Stage 4: context of each jessr (plan.md, stage 4).

Usage:  ../.venv/bin/python pipeline/context.py [outputs/jessour_condition.geojson]
Writes  outputs/jessour_context.geojson

  catchment_m2     upstream area draining to the jessr. D8 flow accumulation on the 30 m DEM
                   (pits filled with a priority flood), snapped to the strongest flow cell within
                   45 m. Pure numpy: no pysheds needed.
  slope_deg        DEM slope at the jessr
  rain_mm          CHIRPS mean annual rainfall 2006-2025 at the jessr
  dist_village_m   nearest OSM place (village, hamlet...)
  dist_farmland_m  nearest OSM farmland / orchard
  dist_dam_m       nearest OSM dam / reservoir
  dist_heritage_m  nearest OSM historic / tourism feature
  dist_road_m      nearest OSM road
Distances use a local metric projection (the zone is only ~10 km wide, error < 0.1 %).
"""
import heapq
import json
import math
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import transform as warp_transform
from shapely.geometry import Point, shape
import shapely
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parents[1]
DS = ROOT / "dataset"
OUT = ROOT / "outputs"
LON0, LAT0 = 10.195, 33.245  # zone centre
KX, KY = 111320 * math.cos(math.radians(LAT0)), 110540


def to_m(lon, lat):
    return (lon - LON0) * KX, (lat - LAT0) * KY


# ------------------------------------------------------------------ flow accumulation
D8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def fill_pits(dem):
    """Priority-flood: raise every closed depression to its spill level."""
    h, w = dem.shape
    filled = dem.copy()
    seen = np.zeros_like(dem, bool)
    pq = []
    for r in range(h):
        for c in (0, w - 1):
            heapq.heappush(pq, (float(filled[r, c]), r, c)); seen[r, c] = True
    for c in range(1, w - 1):
        for r in (0, h - 1):
            heapq.heappush(pq, (float(filled[r, c]), r, c)); seen[r, c] = True
    while pq:
        z, r, c = heapq.heappop(pq)
        for dr, dc in D8:
            rr, cc = r + dr, c + dc
            if 0 <= rr < h and 0 <= cc < w and not seen[rr, cc]:
                seen[rr, cc] = True
                filled[rr, cc] = max(filled[rr, cc], z + 1e-4)  # tiny gradient so flats drain
                heapq.heappush(pq, (float(filled[rr, cc]), rr, cc))
    return filled


def flow_accumulation(dem):
    """D8: each cell sends its area to the steepest-descent neighbour, highest cells first."""
    h, w = dem.shape
    z = fill_pits(dem)
    pad = np.pad(z, 1, constant_values=np.inf)
    best = np.zeros((h, w)); target = np.full((h, w), -1, np.int64)
    idx = np.arange(h * w).reshape(h, w)
    for dr, dc in D8:
        nb = pad[1 + dr:1 + dr + h, 1 + dc:1 + dc + w]
        drop = (z - nb) / math.hypot(dr, dc)
        better = drop > best
        best[better] = drop[better]
        rr, cc = np.clip(np.arange(h)[:, None] + dr, 0, h - 1), np.clip(np.arange(w)[None, :] + dc, 0, w - 1)
        target[better] = idx[rr, cc][better]
    acc = np.ones(h * w)
    tflat = target.ravel()
    for i in np.argsort(-z.ravel(), kind="stable"):
        if tflat[i] >= 0:
            acc[tflat[i]] += acc[i]
    return acc.reshape(h, w)


# ------------------------------------------------------------------ OSM layers
def osm_tree(name, keep=lambda p: True):
    gj = json.loads((DS / "osm" / f"{name}.geojson").read_text())
    to_m_xy = lambda xy: np.column_stack(to_m(xy[:, 0], xy[:, 1]))
    geoms = [shapely.transform(shape(f["geometry"]), to_m_xy)
             for f in gj["features"] if keep(f["properties"])]
    return STRtree(geoms), geoms


def nearest_dist(tree_geoms, pts):
    tree, geoms = tree_geoms
    if not geoms:
        return [float("nan")] * len(pts)
    return [float(geoms[tree.nearest(p)].distance(p)) for p in pts]


def sample(path, lons, lats, crs_src="EPSG:4326"):
    with rasterio.open(path) as src:
        xs, ys = (lons, lats) if src.crs.to_string() == crs_src else warp_transform(crs_src, src.crs, lons, lats)
        nod = src.nodata
        vals = [float(v[0]) for v in src.sample(list(zip(xs, ys)))]
        return [float("nan") if (nod is not None and v == nod) or not math.isfinite(v) else v for v in vals]


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT / "jessour_condition.geojson"
    gj = json.loads(src.read_text())
    feats = gj["features"]
    lons = [f["properties"]["lon"] for f in feats]
    lats = [f["properties"]["lat"] for f in feats]

    print("flow accumulation on the DEM ...")
    with rasterio.open(DS / "dem" / "copdem_glo30_utm.tif") as dem_src:
        dem = dem_src.read(1).astype("float64")
        cell = abs(dem_src.transform.a)
        acc = flow_accumulation(dem)
        xs, ys = warp_transform("EPSG:4326", dem_src.crs, lons, lats)
        inv = ~dem_src.transform
    snap = int(math.ceil(45 / cell))
    catch = []
    for x, y in zip(xs, ys):
        c, r = inv * (x, y)
        # detections at the very edge of the zone can fall just outside the DEM grid: clamp
        r, c = min(max(int(r), 0), acc.shape[0] - 1), min(max(int(c), 0), acc.shape[1] - 1)
        win = acc[max(r - snap, 0):r + snap + 1, max(c - snap, 0):c + snap + 1]
        catch.append(float(win.max()) * cell * cell if win.size else float("nan"))

    slope = sample(DS / "dem" / "slope_deg.tif", lons, lats)
    rain = sample(DS / "chirps" / "chirps_mean_20yrs_mm.tif", lons, lats)

    print("distances to OSM features ...")
    pts = [Point(*to_m(lo, la)) for lo, la in zip(lons, lats)]
    layers = {
        "dist_village_m": osm_tree("places", lambda p: p.get("place") in {"village", "hamlet", "town", "isolated_dwelling", "locality", "neighbourhood"}),
        "dist_farmland_m": osm_tree("landuse_farming"),
        "dist_dam_m": osm_tree("dams_reservoirs"),
        "dist_heritage_m": osm_tree("heritage"),
        "dist_road_m": osm_tree("roads", lambda p: p.get("highway") not in {"path", "footway", "steps"}),
    }
    dists = {k: nearest_dist(v, pts) for k, v in layers.items()}

    for i, f in enumerate(feats):
        fin = lambda v, nd=0: round(v, nd) if math.isfinite(v) else None
        rain_i = rain[i] if math.isfinite(rain[i]) else float(np.nanmean(rain))   # zone mean if off-grid
        f["properties"].update({"catchment_m2": fin(catch[i]), "slope_deg": fin(slope[i], 1),
                                "rain_mm": round(rain_i, 1),
                                **{k: round(v[i]) if math.isfinite(v[i]) else None for k, v in dists.items()}})
    gj.setdefault("metadata", {})["context"] = {"dem_cell_m": cell, "snap_m": 45, "chirps": "mean 2006-2025"}
    (OUT / "jessour_context.geojson").write_text(json.dumps(gj))
    c = np.array(catch) / 1e4
    print(f"catchment ha p10/p50/p90: {np.round(np.nanpercentile(c, [10, 50, 90]), 1)} | rain mm: "
          f"{min(rain):.0f}-{max(rain):.0f} | road m p50: {np.nanmedian(dists['dist_road_m']):.0f}")
    print(f"{len(feats)} jessour -> outputs/jessour_context.geojson")


if __name__ == "__main__":
    main()
