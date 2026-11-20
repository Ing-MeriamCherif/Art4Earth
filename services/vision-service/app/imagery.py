"""Satellite image of a zone, the same way the training tiles were made (vision-model/scripts/download_highres.py):
Esri World Imagery web tiles at zoom 18 (~0.5 m per pixel), stitched and cut to one 640 x 640 model tile
centred on the zone. Also turns pixel boxes back into WGS84 coordinates.

Esri World Imagery: non-commercial demo use only (see README, "Data and licences").
"""
from __future__ import annotations

import math
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

ZOOM = 18
TILE = 256
SIZE = 640
ORIGIN = 20037508.342789244            # half the Web Mercator world width (m)
RES = 2 * ORIGIN / (TILE * 2 ** ZOOM)  # 0.5972 m per pixel at zoom 18
URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
SOURCE = "Esri World Imagery (zoom 18)"
R_EARTH = 6378137.0


def _global_px(lat: float, lon: float) -> tuple[float, float]:
    x = math.radians(lon) * R_EARTH
    y = math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * R_EARTH
    return (x + ORIGIN) / RES, (ORIGIN - y) / RES


def _lonlat(gx: float, gy: float) -> tuple[float, float]:
    x, y = gx * RES - ORIGIN, ORIGIN - gy * RES
    return math.degrees(x / R_EARTH), math.degrees(2 * math.atan(math.exp(y / R_EARTH)) - math.pi / 2)


def _tile(x: int, y: int) -> np.ndarray:
    req = urllib.request.Request(URL.format(z=ZOOM, x=x, y=y), headers={"User-Agent": "memoire-de-leau/1.0"})
    with urllib.request.urlopen(req, timeout=10) as r:
        img = cv2.imdecode(np.frombuffer(r.read(), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"unreadable imagery tile {x},{y}")
    return img


class ZoneImage:
    """640 x 640 BGR image centred on (lat, lon) + its pixel -> WGS84 transform."""

    def __init__(self, lat: float, lon: float):
        cx, cy = _global_px(lat, lon)
        self.left, self.top = math.floor(cx - SIZE / 2), math.floor(cy - SIZE / 2)
        self.lat = lat
        tx0, ty0 = self.left // TILE, self.top // TILE
        tx1, ty1 = (self.left + SIZE - 1) // TILE, (self.top + SIZE - 1) // TILE
        coords = [(x, y) for y in range(ty0, ty1 + 1) for x in range(tx0, tx1 + 1)]
        with ThreadPoolExecutor(4) as pool:
            tiles = list(pool.map(lambda c: _tile(*c), coords))
        mosaic = np.zeros(((ty1 - ty0 + 1) * TILE, (tx1 - tx0 + 1) * TILE, 3), np.uint8)
        for (x, y), t in zip(coords, tiles):
            mosaic[(y - ty0) * TILE:(y - ty0 + 1) * TILE, (x - tx0) * TILE:(x - tx0 + 1) * TILE] = t[:TILE, :TILE]
        ox, oy = self.left - tx0 * TILE, self.top - ty0 * TILE
        self.image = np.ascontiguousarray(mosaic[oy:oy + SIZE, ox:ox + SIZE])

    def georeference(self, box: dict) -> dict:
        """Pixel box -> centre lat/lon, outline and dike length (long side, ground metres)."""
        x0, y0, x1, y1 = (box[k] for k in ("x0", "y0", "x1", "y1"))
        corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
        outline = [[round(v, 7) for v in _lonlat(self.left + x, self.top + y)] for x, y in corners]
        lon, lat = _lonlat(self.left + (x0 + x1) / 2, self.top + (y0 + y1) / 2)
        length = max(x1 - x0, y1 - y0) * RES * math.cos(math.radians(lat))
        return {**box, "lat": round(lat, 7), "lon": round(lon, 7), "boxLonLat": outline, "lengthM": round(length, 1)}
