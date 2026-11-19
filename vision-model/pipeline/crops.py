"""Image crop of every scored jessr with its box drawn (OpenCV), for the app's cards.

Usage:  ../.venv/bin/python pipeline/crops.py [outputs/jessour_scored.geojson]
Writes  outputs/crops/<id>.jpg   (320 x 320, box coloured by condition)
"""
import json
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
TILES = ROOT / "dataset" / "highres"
OUT = ROOT / "outputs" / "crops"
SIZE = 320
COLOR = {"working": (80, 175, 76), "degrading": (0, 152, 255), "abandoned": (54, 67, 244), "unknown": (180, 180, 180)}


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "outputs" / "jessour_scored.geojson"
    feats = json.loads(src.read_text())["features"]
    OUT.mkdir(parents=True, exist_ok=True)
    cache = {}
    for f in feats:
        p = f["properties"]
        if p["tile"] not in cache:
            cache = {p["tile"]: cv2.imread(str(TILES / p["tile"]))}  # one tile in memory at a time
        img = cache[p["tile"]]
        x0, y0, x1, y1 = map(int, p["box_px"])
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        half = max(SIZE // 2, (max(x1 - x0, y1 - y0) // 2) + 40)
        cx, cy = min(max(cx, half), 640 - half), min(max(cy, half), 640 - half)
        crop = img[max(cy - half, 0):cy + half, max(cx - half, 0):cx + half].copy()
        ox, oy = max(cx - half, 0), max(cy - half, 0)
        cv2.rectangle(crop, (x0 - ox, y0 - oy), (x1 - ox, y1 - oy), COLOR.get(p["condition"], (255, 255, 255)), 3)
        crop = cv2.resize(crop, (SIZE, SIZE), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(OUT / f"{p['id']}.jpg"), crop, [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(f"{len(feats)} crops -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
