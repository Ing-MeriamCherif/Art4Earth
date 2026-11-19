"""Stage 2.2: test OpenCV CLAHE contrast enhancement on 10 labelled tiles.

Usage:  ../.venv/bin/python scripts/review/clahe_test.py
Output: dataset/clahe_test/<tile>.jpg   original | CLAHE, side by side

CLAHE runs on the L channel of LAB so colours are kept (vegetation stays green).
The final keep/drop decision is made by mAP in the Kaggle notebook, which trains
with and without CLAHE using the same function (see clahe() below).
"""
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
LB = ROOT / "dataset" / "labeling"
OUT = ROOT / "dataset" / "clahe_test"


def clahe(bgr, clip=2.0, grid=8):
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=clip, tileGridSize=(grid, grid)).apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    done = json.load(open(LB / "done.json"))
    files = [f for f in done if (LB / "labels" / f"{Path(f).stem}.txt").exists()
             and (LB / "labels" / f"{Path(f).stem}.txt").read_text().strip()][:10]
    for f in files:
        img = cv2.imread(str(ROOT / "dataset" / "highres" / f))
        side = np.hstack([img, np.full((640, 10, 3), 30, np.uint8), clahe(img)])
        cv2.putText(side, "original", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
        cv2.putText(side, "CLAHE", (660, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
        cv2.imwrite(str(OUT / Path(f).name), side, [cv2.IMWRITE_JPEG_QUALITY, 88])
    print(f"{len(files)} comparisons -> {OUT}")


if __name__ == "__main__":
    main()
