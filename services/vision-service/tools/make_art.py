"""Build the NDVI art layers for the frontend's "Mémoire" page (run once, on the host venv).

Usage (from the repo root):  .venv/bin/python services/vision-service/tools/make_art.py
Reads   vision-model/dataset/sentinel2/{2018,2026}_spring/ndvi_median.tif   (read-only)
Writes  services/vision-service/static/art/
          ndvi_2018.png, ndvi_2026.png   NDVI percentile-ranked per year, poster palette, transparent nodata
          ndvi_change.png                gain (green) / loss (terracotta) between the two springs
          layers.json                    WGS84 bounds for a Leaflet imageOverlay
Each year is ranked against its own spring (same method as pipeline/condition.py), so the
two images are comparable even though the absolute NDVI differs between years.
"""
import json
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.warp import Resampling, calculate_default_transform, reproject

ROOT = Path(__file__).resolve().parents[3]
S2 = ROOT / "vision-model" / "dataset" / "sentinel2"
OUT = Path(__file__).resolve().parents[1] / "static" / "art"

# Poster palette: dry earth -> ochre -> olive -> deep green
STOPS = [(0.0, (226, 196, 139)), (0.55, (217, 164, 65)), (0.8, (110, 139, 61)), (1.0, (31, 92, 58))]


def ramp(v):
    v = np.clip(v, 0, 1)
    out = np.zeros(v.shape + (3,), np.float32)
    for (a, ca), (b, cb) in zip(STOPS, STOPS[1:]):
        m = (v >= a) & (v <= b)
        t = ((v - a) / (b - a))[m][:, None]
        out[m] = np.array(ca) * (1 - t) + np.array(cb) * t
    return out.astype(np.uint8)


def to_wgs84(path):
    with rasterio.open(path) as src:
        tr, w, h = calculate_default_transform(src.crs, "EPSG:4326", src.width, src.height, *src.bounds)
        dst = np.full((h, w), np.nan, np.float32)
        reproject(rasterio.band(src, 1), dst, src_transform=src.transform, src_crs=src.crs, dst_transform=tr,
                  dst_crs="EPSG:4326", resampling=Resampling.bilinear, dst_nodata=np.nan)
    west, north = tr.c, tr.f
    east, south = west + tr.a * w, north + tr.e * h
    return dst, [south, west, north, east]


def rank(a):
    ok = np.isfinite(a)
    flat = np.sort(a[ok])
    r = np.full(a.shape, np.nan, np.float32)
    r[ok] = np.searchsorted(flat, a[ok]) / len(flat)
    return r


def save(rgb, alpha, name, scale=1):  # frontend renders pixelated
    img = Image.fromarray(np.dstack([rgb, alpha]).astype(np.uint8), "RGBA")
    if scale > 1:
        img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
    img.save(OUT / name, optimize=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ranks, bounds = {}, None
    for year in (2018, 2026):
        a, bounds = to_wgs84(S2 / f"{year}_spring" / "ndvi_median.tif")
        ranks[year] = rank(a)
        alpha = np.where(np.isfinite(a), 235, 0)
        save(ramp(np.nan_to_num(ranks[year])), alpha, f"ndvi_{year}.png")
    d = ranks[2026] - ranks[2018]
    ok = np.isfinite(d)
    rgb = np.zeros(d.shape + (3,), np.uint8)
    rgb[d > 0] = (47, 122, 74)
    rgb[d <= 0] = (194, 65, 45)
    alpha = np.where(ok, np.clip(np.abs(np.nan_to_num(d)) * 900, 0, 230), 0)
    save(rgb, alpha, "ndvi_change.png")
    meta = {"bounds_sw_ne": [[bounds[0], bounds[1]], [bounds[2], bounds[3]]], "crs": "EPSG:4326",
            "layers": {"ndvi_2018": "Végétation printemps 2018 (rang dans la zone)",
                       "ndvi_2026": "Végétation printemps 2026 (rang dans la zone)",
                       "ndvi_change": "Évolution 2018 → 2026 : vert = gain, terre cuite = perte"},
            "source": "Contains modified Copernicus Sentinel data 2018, 2026"}
    (OUT / "layers.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print("art layers ->", OUT, meta["bounds_sw_ne"])


if __name__ == "__main__":
    main()
