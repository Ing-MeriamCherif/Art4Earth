"""Download Esri World Imagery (zoom 18, ~0.5 m) for the demo zone and cut it into
640x640 YOLO tiles with overlap, keeping each tile's georeference.

Usage:  ../.venv/bin/python scripts/download_highres.py

Output (dataset/highres/):
  xyz_cache/18/{x}/{y}.jpg   raw 256 px web tiles (cache, safe to delete after)
  tiles/r{row:03d}_c{col:03d}.jpg   640x640 tiles for labelling / inference
  tiles_index.geojson        one polygon per tile: file, EPSG:3857 transform, cloud fraction
  overview.jpg               downscaled view of the whole zone

Georeference: a pixel (px, py) in a tile maps to EPSG:3857 as
  X = origin_x + px * pixel_size,  Y = origin_y - py * pixel_size
(origin_x, origin_y, pixel_size are stored per tile in tiles_index.geojson).
Esri imagery: non-commercial hackathon demo use only. Attribution: "Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community".
"""
import io
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import requests
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dataset" / "highres"
BBOX = (10.14, 33.20, 10.25, 33.29)  # same zone as download_data.py
Z = 18
TILE, STRIDE = 640, 576  # 64 px overlap
URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
UA = {"User-Agent": "memoire-de-leau-hackathon/0.1"}
EARTH = 2 * math.pi * 6378137
PIX = EARTH / (256 * 2 ** Z)  # metres (EPSG:3857) per pixel


def global_px(lon, lat):
    n = 256 * 2 ** Z
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def merc_to_lonlat(X, Y):
    return math.degrees(X / 6378137), math.degrees(math.atan(math.sinh(Y / 6378137)))


session = requests.Session()
session.headers.update(UA)


def fetch(xy):
    x, y = xy
    path = OUT / "xyz_cache" / str(Z) / str(x) / f"{y}.jpg"
    if path.exists():
        return
    for attempt in range(4):
        try:
            r = session.get(URL.format(z=Z, x=x, y=y), timeout=30)
            if r.status_code == 200:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(r.content)
                return
        except requests.RequestException:
            pass
        time.sleep(2 * (attempt + 1))
    print(f"  failed tile {x},{y}")


def load(x, y):
    path = OUT / "xyz_cache" / str(Z) / str(x) / f"{y}.jpg"
    if not path.exists():
        return np.zeros((256, 256, 3), np.uint8)
    return np.asarray(Image.open(path).convert("RGB"))


def cloud_fraction(img):
    # Bright, low-saturation pixels ~ cloud/haze (rough heuristic for skipping tiles).
    f = img.astype(np.float32)
    mx, mn = f.max(axis=2), f.min(axis=2)
    return float(np.mean((mx > 190) & ((mx - mn) < 25)))


def main():
    x0, y0 = global_px(BBOX[0], BBOX[3])
    x1, y1 = global_px(BBOX[2], BBOX[1])
    x0, y0 = int(x0), int(y0)
    width, height = int(x1) - x0, int(y1) - y0
    cols = math.ceil((width - TILE) / STRIDE) + 1
    rows = math.ceil((height - TILE) / STRIDE) + 1
    tx = range(x0 // 256, (x0 + (cols - 1) * STRIDE + TILE) // 256 + 1)
    ty = range(y0 // 256, (y0 + (rows - 1) * STRIDE + TILE) // 256 + 1)
    print(f"Zone {width}x{height} px at ~{PIX * math.cos(math.radians(33.25)):.2f} m/px")
    print(f"Downloading {len(tx) * len(ty)} web tiles ...")
    with ThreadPoolExecutor(4) as pool:
        for i, _ in enumerate(pool.map(fetch, [(x, y) for x in tx for y in ty]), 1):
            if i % 500 == 0:
                print(f"  {i}/{len(tx) * len(ty)}")

    print(f"Cutting {rows}x{cols} = {rows * cols} tiles of {TILE}px ...")
    (OUT / "tiles").mkdir(parents=True, exist_ok=True)
    feats = []
    ov_scale = 16
    overview = Image.new("RGB", (width // ov_scale + 1, height // ov_scale + 1))
    for r in range(rows):
        for c in range(cols):
            gx, gy = x0 + c * STRIDE, y0 + r * STRIDE
            ax, ay = gx // 256, gy // 256
            bx, by = (gx + TILE - 1) // 256, (gy + TILE - 1) // 256
            block = np.vstack([np.hstack([load(x, y) for x in range(ax, bx + 1)])
                               for y in range(ay, by + 1)])
            ox, oy = gx - ax * 256, gy - ay * 256
            img = block[oy:oy + TILE, ox:ox + TILE]
            name = f"r{r:03d}_c{c:03d}.jpg"
            Image.fromarray(img).save(OUT / "tiles" / name, quality=92)
            overview.paste(Image.fromarray(img).resize((TILE // ov_scale, TILE // ov_scale)),
                           ((c * STRIDE) // ov_scale, (r * STRIDE) // ov_scale))
            ox_m = gx * PIX - EARTH / 2
            oy_m = EARTH / 2 - gy * PIX
            corners = [merc_to_lonlat(ox_m + dx * TILE * PIX, oy_m - dy * TILE * PIX)
                       for dx, dy in ((0, 0), (1, 0), (1, 1), (0, 1), (0, 0))]
            feats.append({"type": "Feature",
                          "geometry": {"type": "Polygon", "coordinates": [corners]},
                          "properties": {"file": f"tiles/{name}", "row": r, "col": c,
                                         "origin_x": ox_m, "origin_y": oy_m, "pixel_size": PIX,
                                         "crs": "EPSG:3857",
                                         "cloud_fraction": round(cloud_fraction(img), 3)}})
    (OUT / "tiles_index.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    overview.save(OUT / "overview.jpg", quality=85)
    clouds = np.array([f["properties"]["cloud_fraction"] for f in feats])
    print(f"Done: {len(feats)} tiles, {np.mean(clouds > 0.3):.0%} look cloudy (>30%)")


if __name__ == "__main__":
    main()
