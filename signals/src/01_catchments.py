"""Step 1: D8 catchment per jessr from the Copernicus GLO-30 DEM.

DEM clipped to bbox + buffer, reprojected to UTM 32N at 30 m, pits/depressions filled,
flats resolved, D8 flow direction + accumulation (pysheds). Each point is snapped to the
max-accumulation cell within `snap_radius_m`, its catchment is delineated and polygonised.
Areas outside [min_area_m2, max_area_m2] or failed delineations -> buffer fallback.

Out: data/interim/catchments.geojson (EPSG:32632)
"""
from __future__ import annotations

import argparse

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio import features
from rasterio.enums import Resampling
from rasterio.transform import from_origin, rowcol
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_bounds
from shapely.geometry import shape
from shapely.ops import unary_union

from common import INTERIM, bbox_buffered, decision, load_config, log, metric_crs, qc_report, resolve

DIRMAP = (64, 128, 1, 2, 4, 8, 16, 32)


def prepare_dem(cfg) -> str:
    """Write the buffered UTM DEM to interim/ (idempotent). Local file if it covers, else COG."""
    out = INTERIM / "dem_utm.tif"
    if out.exists():
        return str(out)
    res = cfg["dem"]["res_m"]
    w, s, e, n = transform_bounds("EPSG:4326", metric_crs(cfg), *bbox_buffered(cfg))
    w, s, e, n = (np.floor(w / res) * res, np.floor(s / res) * res,
                  np.ceil(e / res) * res, np.ceil(n / res) * res)
    width, height = int((e - w) / res), int((n - s) / res)
    transform = from_origin(w, n, res, res)

    src_path = resolve(cfg["dem"]["local"])
    use_local = False
    if src_path.exists():
        with rasterio.open(src_path) as src:
            b = transform_bounds(src.crs, metric_crs(cfg), *src.bounds)
            use_local = b[0] <= w and b[1] <= s and b[2] >= e and b[3] >= n
    url = str(src_path) if use_local else cfg["dem"]["cog_url"]
    if not use_local:
        decision("DEM read from the Copernicus GLO-30 COG on AWS (local dataset/dem file missing "
                 "or not covering bbox + 2 km buffer).")
    log.info("reading DEM from %s", url)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", AWS_NO_SIGN_REQUEST="YES"):
        with rasterio.open(url) as src:
            with WarpedVRT(src, crs=metric_crs(cfg), transform=transform, width=width,
                           height=height, resampling=Resampling.bilinear) as vrt:
                arr = vrt.read(1).astype("float32")
    with rasterio.open(out, "w", driver="GTiff", height=height, width=width, count=1,
                       dtype="float32", crs=metric_crs(cfg), transform=transform,
                       nodata=-9999, compress="deflate") as dst:
        dst.write(arr, 1)
    return str(out)


def slope_deg(dem: np.ndarray, res: float) -> np.ndarray:
    gy, gx = np.gradient(dem.astype("float64"), res)
    return np.degrees(np.arctan(np.hypot(gx, gy)))


def hydro_grids(dem_path: str):
    if not hasattr(np, "in1d"):   # pysheds still calls np.in1d (removed in NumPy 2.4)
        np.in1d = np.isin
    from pysheds.grid import Grid
    grid = Grid.from_raster(dem_path)
    dem = grid.read_raster(dem_path)
    filled = grid.fill_depressions(grid.fill_pits(dem))
    inflated = grid.resolve_flats(filled)
    fdir = grid.flowdir(inflated, dirmap=DIRMAP)
    acc = grid.accumulation(fdir, dirmap=DIRMAP)
    return grid, fdir, np.asarray(acc)


def snap(acc: np.ndarray, r: int, c: int, radius_px: int) -> tuple[int, int]:
    """Max-accumulation cell within a circular window of radius_px around (r, c)."""
    r0, r1 = max(r - radius_px, 0), min(r + radius_px + 1, acc.shape[0])
    c0, c1 = max(c - radius_px, 0), min(c + radius_px + 1, acc.shape[1])
    win = acc[r0:r1, c0:c1].astype(float).copy()
    rr, cc = np.ogrid[r0:r1, c0:c1]
    win[(rr - r) ** 2 + (cc - c) ** 2 > radius_px ** 2] = -1
    i, j = np.unravel_index(np.argmax(win), win.shape)
    return r0 + i, c0 + j


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    args = ap.parse_args()
    cfg = load_config(args.config)
    cc = cfg["catchment"]

    pts = gpd.read_file(INTERIM / "jessour_points.geojson").to_crs(metric_crs(cfg))
    dem_path = prepare_dem(cfg)
    with rasterio.open(dem_path) as src:
        dem = src.read(1).astype("float64")
        transform, res = src.transform, src.res[0]
    slope = slope_deg(dem, res)
    grid, fdir, acc = hydro_grids(dem_path)
    radius_px = max(int(round(cc["snap_radius_m"] / res)), 1)

    rows = []
    for _, p in pts.iterrows():
        x, y = p.geometry.x, p.geometry.y
        r, c = rowcol(transform, x, y)
        rec = {"jessr_id": p["jessr_id"], "catchment_method": "buffer", "geometry": None,
               "snap_acc_cells": np.nan}
        inside = 0 <= r < dem.shape[0] and 0 <= c < dem.shape[1]
        rec["elevation_m"] = float(dem[r, c]) if inside else np.nan
        if inside:
            try:
                rs, cs = snap(acc, r, c, radius_px)
                rec["snap_acc_cells"] = float(acc[rs, cs])
                mask = np.asarray(grid.catchment(x=cs, y=rs, fdir=fdir, dirmap=DIRMAP,
                                                 xytype="index")).astype(bool)
                area = mask.sum() * res * res
                if cc["min_area_m2"] <= area <= cc["max_area_m2"]:
                    polys = [shape(g) for g, v in features.shapes(mask.astype("uint8"),
                                                                  mask=mask, transform=transform) if v]
                    rec["geometry"] = unary_union(polys)
                    rec["catchment_method"] = "d8"
                    rec["slope_mean_deg"] = float(np.nanmean(slope[mask]))
                else:
                    rec["d8_area_m2_rejected"] = float(area)
            except Exception as exc:  # noqa: BLE001
                log.warning("%s: delineation failed (%s)", p["jessr_id"], exc)
        if rec["geometry"] is None:
            buf = p.geometry.buffer(cc["fallback_buffer_m"])
            rec["geometry"] = buf
            m = features.geometry_mask([buf], dem.shape, transform, invert=True)
            rec["slope_mean_deg"] = float(np.nanmean(slope[m])) if m.any() else np.nan
        rows.append(rec)

    out = gpd.GeoDataFrame(rows, geometry="geometry", crs=metric_crs(cfg))
    out["catchment_area_m2"] = out.geometry.area.round(0)
    if "d8_area_m2_rejected" not in out:
        out["d8_area_m2_rejected"] = np.nan
    # water need of the terrace behind the dike (read by the water model as need_m3)
    nc = cfg.get("need", {"mode": "fixed"})
    length = out["jessr_id"].map(pts.set_index("jessr_id").get("length_m", pd.Series(dtype=float)))
    if nc["mode"] == "terrace":
        out["terrace_area_m2"] = (length * nc["terrace_depth_m"]).round(0)
        out["need_m3"] = (out["terrace_area_m2"] * nc["crop_deficit_mm"] / 1000).round(0)
        decision(f"Water need per jessr = dike length × {nc['terrace_depth_m']} m terrace depth × "
                 f"{nc['crop_deficit_mm']} mm crop deficit (olive/fig need not covered by rain on the terrace); "
                 f"sites without a length use {cfg['water']['need_m3_default']} m³.")
    else:
        out["terrace_area_m2"] = np.nan
        out["need_m3"] = np.nan
    out = out[["jessr_id", "catchment_method", "catchment_area_m2", "slope_mean_deg",
               "elevation_m", "snap_acc_cells", "d8_area_m2_rejected", "terrace_area_m2", "need_m3", "geometry"]]
    out.to_file(INTERIM / "catchments.geojson", driver="GeoJSON")

    share_fb = (out["catchment_method"] == "buffer").mean()
    rej = out["d8_area_m2_rejected"].dropna()
    decision(f"Catchments: D8 areas outside [{cc['min_area_m2']}, {cc['max_area_m2']}] m² replaced by a "
             f"{cc['fallback_buffer_m']} m buffer (catchment_method='buffer').")
    qc_report("01_catchments", out, ["catchment_method", "catchment_area_m2", "slope_mean_deg",
                                     "elevation_m", "snap_acc_cells"],
              [f"share of buffer fallbacks: {share_fb:.1%}",
               f"rejected D8 too small: {(rej < cc['min_area_m2']).sum()}, too large: "
               f"{(rej > cc['max_area_m2']).sum()}",
               f"every jessr has a polygon: {out.geometry.notna().all() and len(out) == len(pts)}"])


if __name__ == "__main__":
    main()
