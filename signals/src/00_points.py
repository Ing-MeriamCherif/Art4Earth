"""Step 0: jessr points from YOLO detections, YOLO labels, or an OSM proxy.

Sources (config `points.source`):
  yolo       detections file: a GeoJSON of points (confidence, tile_id) or a folder of
             YOLO prediction .txt files (cls xc yc w h conf) named like the tiles.
  labels     the hand-reviewed YOLO training labels (confidence = 1).
  osm_proxy  dams/weirs + farmland/orchards from OpenStreetMap, used while the satellite
             module is still in development.
  auto       yolo if the detections file exists, else `fallback_source`.

Out: data/interim/jessour_points.geojson (jessr_id, lon, lat, confidence, source, tile_id)
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import requests
from shapely.geometry import Point, box

from common import (INTERIM, RAW, bbox_buffered, decision, load_config, log, metric_crs,
                    qc_report, resolve, vision_conf)


# ---------------------------------------------------------------- tile georeference
def load_tiles(cfg) -> pd.DataFrame:
    with open(resolve(cfg["points"]["tiles_index"])) as f:
        feats = json.load(f)["features"]
    rows = []
    for ft in feats:
        p = ft["properties"]
        rows.append({"tile_id": Path(p["file"]).stem, "origin_x": p["origin_x"],
                     "origin_y": p["origin_y"], "pixel_size": p["pixel_size"], "crs": p["crs"]})
    return pd.DataFrame(rows).set_index("tile_id")


def boxes_to_points(df: pd.DataFrame, tiles: pd.DataFrame, tile_px: int) -> gpd.GeoDataFrame:
    """YOLO normalised box centres (xc, yc in 0-1) -> EPSG:3857 -> EPSG:4326 points."""
    t = tiles.loc[df["tile_id"]]
    x = t["origin_x"].to_numpy() + df["xc"].to_numpy() * tile_px * t["pixel_size"].to_numpy()
    y = t["origin_y"].to_numpy() - df["yc"].to_numpy() * tile_px * t["pixel_size"].to_numpy()
    crs = t["crs"].iloc[0] if len(t) else "EPSG:3857"
    g = gpd.GeoDataFrame(df.reset_index(drop=True), geometry=gpd.points_from_xy(x, y), crs=crs)
    return g.to_crs("EPSG:4326")


def read_yolo_txt_dir(folder: Path, with_conf: bool) -> pd.DataFrame:
    rows = []
    for f in sorted(folder.glob("*.txt")):
        for line in f.read_text().split("\n"):
            parts = line.split()
            if len(parts) < 5:
                continue
            conf = float(parts[5]) if with_conf and len(parts) > 5 else 1.0
            rows.append({"tile_id": f.stem, "xc": float(parts[1]), "yc": float(parts[2]),
                         "confidence": conf})
    return pd.DataFrame(rows, columns=["tile_id", "xc", "yc", "confidence"])


def from_labels(cfg) -> gpd.GeoDataFrame:
    df = read_yolo_txt_dir(resolve(cfg["points"]["labels_dir"]), with_conf=False)
    g = boxes_to_points(df, load_tiles(cfg), cfg["points"]["tile_size_px"])
    g["source"] = "yolo_label"
    return g


def from_yolo(cfg) -> gpd.GeoDataFrame:
    path = resolve(cfg["points"]["yolo_detections"])
    if path.is_dir():
        df = read_yolo_txt_dir(path, with_conf=True)
        g = boxes_to_points(df, load_tiles(cfg), cfg["points"]["tile_size_px"])
    else:
        g = gpd.read_file(path).to_crs("EPSG:4326")
        g["geometry"] = g.geometry.centroid if not (g.geom_type == "Point").all() else g.geometry
        if "confidence" not in g:
            g["confidence"] = g.get("conf", 1.0)
        if "tile_id" not in g:
            g["tile_id"] = g["tile"].map(lambda t: Path(str(t)).stem) if "tile" in g else None
    g["source"] = "yolo_detection"
    if "length_m" not in g:
        g["length_m"] = np.nan
    return g[["tile_id", "confidence", "source", "length_m", "geometry"]]


# ---------------------------------------------------------------- OSM proxy
def overpass_proxy(cfg) -> gpd.GeoDataFrame | None:
    """Fetch dams/weirs and farmland/orchards in bbox+buffer from Overpass (cached in raw/)."""
    cache = RAW / "osm_proxy.geojson"
    if cache.exists():
        return gpd.read_file(cache)
    w, s, e, n = bbox_buffered(cfg)
    parts = []
    for key, vals in cfg["points"]["osm_proxy_tags"].items():
        rx = "|".join(vals)
        parts.append(f'way["{key}"~"^({rx})$"]({s},{w},{n},{e});')
        parts.append(f'relation["{key}"~"^({rx})$"]({s},{w},{n},{e});')
    query = f"[out:json][timeout:90];({''.join(parts)});out tags center;"
    for attempt in range(3):
        try:
            r = requests.post("https://overpass-api.de/api/interpreter", data={"data": query},
                              headers={"User-Agent": "memoire-de-leau-hackathon/0.1"}, timeout=120)
            r.raise_for_status()
            els = r.json()["elements"]
            break
        except Exception as exc:  # noqa: BLE001
            log.warning("Overpass attempt %d failed: %s", attempt + 1, exc)
            time.sleep(5 * (attempt + 1))
    else:
        return None
    rows = []
    for el in els:
        c = el.get("center")
        if not c:
            continue
        tags = el.get("tags", {})
        kind = tags.get("waterway") or tags.get("landuse")
        rows.append({"osm_id": f"{el['type']}/{el['id']}", "kind": kind,
                     "geometry": Point(c["lon"], c["lat"])})
    g = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")
    g.to_file(cache, driver="GeoJSON")
    return g


def local_osm_proxy(cfg) -> gpd.GeoDataFrame:
    """Same proxy from the OSM files already in dataset/osm (bbox only)."""
    d = resolve(cfg["points"]["osm_dir"])
    frames = []
    for fname, key in (("dams_reservoirs.geojson", "waterway"), ("landuse_farming.geojson", "landuse")):
        p = d / fname
        if not p.exists():
            continue
        g = gpd.read_file(p)
        vals = cfg["points"]["osm_proxy_tags"][key]
        g = g[g.get(key).isin(vals)] if key in g else g.iloc[0:0]
        g = g.assign(kind=g[key])
        g_m = g.to_crs(metric_crs(cfg))
        g["geometry"] = g_m.geometry.representative_point().to_crs("EPSG:4326").values
        frames.append(g[["osm_id", "kind", "geometry"]])
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs="EPSG:4326")


def from_osm_proxy(cfg) -> gpd.GeoDataFrame:
    g = overpass_proxy(cfg)
    if g is None or g.empty:
        decision("Overpass unreachable: OSM proxy points taken from dataset/osm files (bbox only).")
        g = local_osm_proxy(cfg)
    g = g.copy()
    g["tile_id"] = None
    g["confidence"] = 1.0
    g["source"] = "osm_" + g["kind"].astype(str)
    cap = cfg["points"]["osm_proxy_max_points"]
    if len(g) > cap:
        g = g.sample(cap, random_state=cfg["seed"])
    return g[["tile_id", "confidence", "source", "geometry"]]


# ---------------------------------------------------------------- shared processing
def dedupe(g: gpd.GeoDataFrame, dist_m: float, crs_m: str) -> gpd.GeoDataFrame:
    """Merge points closer than dist_m (overlapping tiles): keep the most confident one."""
    gm = g.to_crs(crs_m).sort_values("confidence", ascending=False).reset_index(drop=True)
    xy = np.c_[gm.geometry.x, gm.geometry.y]
    keep = np.ones(len(gm), bool)
    from scipy.spatial import cKDTree
    tree = cKDTree(xy)
    for i in range(len(gm)):
        if not keep[i]:
            continue
        for j in tree.query_ball_point(xy[i], dist_m):
            if j > i:
                keep[j] = False
    return gm[keep].to_crs("EPSG:4326")


def tile_for_points(g: gpd.GeoDataFrame, cfg) -> pd.Series:
    """Tile id containing each point (first match), for spatial CV grouping."""
    try:
        tiles = gpd.read_file(resolve(cfg["points"]["tiles_index"]))
    except Exception:  # noqa: BLE001
        return g["tile_id"]
    tiles["tid"] = tiles["file"].map(lambda f: Path(f).stem)
    j = gpd.sjoin(g[["geometry"]], tiles[["tid", "geometry"]], how="left", predicate="within")
    j = j[~j.index.duplicated()]
    return g["tile_id"].fillna(j["tid"])


def build_points(cfg) -> gpd.GeoDataFrame:
    src = cfg["points"]["source"]
    if src == "auto":
        src = "yolo" if resolve(cfg["points"]["yolo_detections"]).exists() else cfg["points"]["fallback_source"]
    if src != "yolo":
        decision(f"Points source = '{src}': YOLO detections not available yet "
                 f"(satellite module in development). Rerun step 0 when "
                 f"{cfg['points']['yolo_detections']} exists.")
    if src == "osm_proxy":
        decision("OSM proxy = centroids of dams/weirs (waterway=dam|weir) and farmland/orchards in "
                 "bbox + buffer. They stand in for jessour so the pipeline can be tested end to end; "
                 "their numbers are not jessr results.")
    g = {"yolo": from_yolo, "labels": from_labels, "osm_proxy": from_osm_proxy}[src](cfg)
    mc = cfg["points"]["min_conf"]
    if mc == "auto":
        mc = vision_conf(cfg, "production_conf", cfg["points"]["min_conf_default"])
        if src == "yolo":
            decision(f"Detections kept at confidence >= {mc:.2f} (vision team production_conf; 5-fold CV: "
                     "about 6 in 10 detections touch a real dike and 6 in 10 dikes are found). The 0.4 of the "
                     "spec would keep only 21 of 2,896 detections.")
    g = g[g["confidence"] >= mc]
    n_raw = len(g)
    g = dedupe(g, cfg["points"]["dedupe_m"], metric_crs(cfg))
    # keep points inside bbox + buffer
    g = g[g.within(box(*bbox_buffered(cfg)))]
    g["tile_id"] = tile_for_points(g, cfg)
    g["lon"] = g.geometry.x.round(6)
    g["lat"] = g.geometry.y.round(6)
    g = g.sort_values(["lat", "lon"], ascending=[False, True]).reset_index(drop=True)
    g["jessr_id"] = [f"J{i + 1:04d}" for i in range(len(g))]
    g.attrs["n_raw"] = n_raw
    if "length_m" not in g:
        g["length_m"] = np.nan
    return g[["jessr_id", "lon", "lat", "confidence", "source", "tile_id", "length_m", "geometry"]]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    ap.add_argument("--source", help="override points.source")
    args = ap.parse_args()
    cfg = load_config(args.config)
    if args.source:
        cfg["points"]["source"] = args.source
    g = build_points(cfg)
    out = INTERIM / "jessour_points.geojson"
    g.to_file(out, driver="GeoJSON")
    qc_report("00_points", g, ["lon", "lat", "confidence", "source", "tile_id"],
              [f"raw points before dedupe: {g.attrs.get('n_raw')}",
               f"points after dedupe ({cfg['points']['dedupe_m']} m): {len(g)}",
               f"written: {out}"])


if __name__ == "__main__":
    main()
