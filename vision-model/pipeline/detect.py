"""Stage 2.5 + 2.6: run the fine-tuned YOLOv8n on the high-res tiles, merge duplicates from
overlapping tiles, and georeference every jessr.

Usage:
  ../.venv/bin/python pipeline/detect.py --image dataset/highres/tiles/r009_c012.jpg   # one image, timed
  ../.venv/bin/python pipeline/detect.py --all                                         # all 1,260 tiles

Reads   models/best.pt, models/best_config.json (CLAHE on/off), dataset/highres/tiles_index.geojson
Writes  outputs/detect_preview/<tile>.jpg      (--image: tile with labelled boxes)
        outputs/detections.geojson             (--all: one Point per jessr + its box polygon)

Georeference (from download_highres.py): pixel (px, py) of a tile maps to EPSG:3857 as
  X = origin_x + px * pixel_size,  Y = origin_y - py * pixel_size
"""
import argparse
import json
import math
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DS = ROOT / "dataset"
OUT = ROOT / "outputs"
MODEL = ROOT / "models" / "best.pt"
CFG = json.loads((ROOT / "models" / "best_config.json").read_text())
IMGSZ = int(CFG.get("imgsz", 640))          # k-fold winner: 960 (thin dikes need more pixels)
TTA = bool(CFG.get("tta", False))           # test-time augmentation (flips + scales)
CONF = float(CFG.get("production_conf", CFG.get("suggested_conf", 0.15)))
R = 6378137.0


def clahe(bgr, clip=2.0, grid=8):
    # Identical to the Kaggle notebook: the model was trained on CLAHE images.
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=clip, tileGridSize=(grid, grid)).apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def prep(path):
    img = cv2.imread(str(path))
    return clahe(img) if CFG.get("clahe") else img


def merc_to_lonlat(X, Y):
    return math.degrees(X / R), math.degrees(math.atan(math.sinh(Y / R)))


def load_model():
    from ultralytics import YOLO
    return YOLO(str(MODEL), task="detect")


def one_image(path, conf):
    t0 = time.perf_counter()
    model = load_model()
    t1 = time.perf_counter()
    img = prep(path)
    t2 = time.perf_counter()
    model.predict(img, imgsz=IMGSZ, conf=conf, augment=TTA, device="cpu", verbose=False)  # warm-up
    t3 = time.perf_counter()
    res = model.predict(img, imgsz=IMGSZ, conf=conf, augment=TTA, device="cpu", verbose=False)[0]
    t4 = time.perf_counter()
    vis = cv2.imread(str(path))
    for i, (b, c) in enumerate(zip(res.boxes.xyxy.numpy(), res.boxes.conf.numpy()), 1):
        x0, y0, x1, y1 = map(int, b)
        cv2.rectangle(vis, (x0, y0), (x1, y1), (40, 40, 255), 2)
        cv2.putText(vis, f"{i} jessr {c:.2f}", (x0, max(y0 - 5, 12)), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                    (40, 40, 255), 1, cv2.LINE_AA)
    out = OUT / "detect_preview" / Path(path).name
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), vis)
    t5 = time.perf_counter()
    print(f"{len(res.boxes)} jessr detected (conf >= {conf}) -> {out.relative_to(ROOT)}")
    print(f"model load {t1 - t0:.2f}s | read+CLAHE {(t2 - t1) * 1000:.0f} ms | first call {(t3 - t2) * 1000:.0f} ms"
          f" | inference {(t4 - t3) * 1000:.0f} ms | draw+save {(t5 - t4) * 1000:.0f} ms")


def merge(dets, iou_thr=0.4, contain_thr=0.6):
    """Greedy NMS in map coordinates. Also drops a box mostly contained in a stronger one
    (a dike cut by a tile edge gives a partial box with low IoU against the full box)."""
    if not dets:
        return []
    b = np.array([d["box3857"] for d in dets])  # x0, y0(top), x1, y1(bottom) in metres
    x0, x1 = b[:, 0], b[:, 2]
    ylo, yhi = np.minimum(b[:, 1], b[:, 3]), np.maximum(b[:, 1], b[:, 3])
    area = (x1 - x0) * (yhi - ylo)
    order = np.argsort([-d["confidence"] for d in dets])
    keep = []
    suppressed = np.zeros(len(dets), bool)
    for i in order:
        if suppressed[i]:
            continue
        keep.append(i)
        iw = np.clip(np.minimum(x1[i], x1) - np.maximum(x0[i], x0), 0, None)
        ih = np.clip(np.minimum(yhi[i], yhi) - np.maximum(ylo[i], ylo), 0, None)
        inter = iw * ih
        iou = inter / (area[i] + area - inter + 1e-9)
        contain = inter / (np.minimum(area[i], area) + 1e-9)
        suppressed |= (iou > iou_thr) | (contain > contain_thr)
    return [dets[i] for i in keep]


def box_to_det(p, px0, py0, px1, py1, conf):
    X0, X1 = p["origin_x"] + px0 * p["pixel_size"], p["origin_x"] + px1 * p["pixel_size"]
    Y0, Y1 = p["origin_y"] - py0 * p["pixel_size"], p["origin_y"] - py1 * p["pixel_size"]
    return {"tile": p["file"], "box_px": [round(v, 1) for v in (px0, py0, px1, py1)],
            "box3857": [X0, Y0, X1, Y1], "confidence": float(conf), "cloud_fraction": p["cloud_fraction"]}


def write_geojson(dets, path, meta, source):
    out = []
    for i, d in enumerate(sorted(dets, key=lambda d: (-d["box3857"][1], d["box3857"][0])), 1):
        X0, Y0, X1, Y1 = d["box3857"]
        lon, lat = merc_to_lonlat((X0 + X1) / 2, (Y0 + Y1) / 2)
        ring = [list(merc_to_lonlat(x, y)) for x, y in ((X0, Y0), (X1, Y0), (X1, Y1), (X0, Y1), (X0, Y0))]
        length_m = max(X1 - X0, Y0 - Y1) * math.cos(math.radians(lat))  # ground metres
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lon, 7), round(lat, 7)]},
                    "properties": {"id": f"J{i:04d}", "lat": round(lat, 7), "lon": round(lon, 7),
                                   "confidence": round(d["confidence"], 3), "tile": d["tile"],
                                   "box_px": d["box_px"], "box_lonlat": [[round(a, 7), round(b, 7)] for a, b in ring],
                                   "length_m": round(length_m, 1), "cloud_fraction": d["cloud_fraction"],
                                   "source": source}})
    OUT.mkdir(exist_ok=True)
    path.write_text(json.dumps({"type": "FeatureCollection", "metadata": meta, "features": out}))
    return out


def from_labels():
    """The hand-labelled boxes as pseudo-detections (to test stages 3-5 without the model)."""
    idx = {f["properties"]["file"]: f["properties"]
           for f in json.loads((DS / "highres" / "tiles_index.geojson").read_text())["features"]}
    dets = []
    for lab in sorted((DS / "labeling" / "labels").glob("*.txt")):
        p = idx[f"tiles/{lab.stem}.jpg"]
        for line in lab.read_text().split("\n"):
            if line.strip():
                _, cx, cy, w, h = map(float, line.split())
                dets.append(box_to_det(p, (cx - w / 2) * 640, (cy - h / 2) * 640, (cx + w / 2) * 640,
                                       (cy + h / 2) * 640, 1.0))
    out = write_geojson(merge(dets), OUT / "labels_as_detections.geojson", {"source": "hand labels"}, "label")
    print(f"{len(dets)} labelled boxes -> {len(out)} after merge -> outputs/labels_as_detections.geojson")


def all_tiles(conf, batch=4):  # 960 px + TTA: small batches keep RAM low
    feats = json.loads((DS / "highres" / "tiles_index.geojson").read_text())["features"]
    model = load_model()
    dets, t0 = [], time.perf_counter()
    for s in range(0, len(feats), batch):
        chunk = feats[s:s + batch]
        imgs = [prep(DS / "highres" / f["properties"]["file"]) for f in chunk]
        for f, res in zip(chunk, model.predict(imgs, imgsz=IMGSZ, conf=conf, augment=TTA, device="cpu", verbose=False)):
            p = f["properties"]
            for b, c in zip(res.boxes.xyxy.numpy(), res.boxes.conf.numpy()):
                dets.append(box_to_det(p, *map(float, b), c))
        done = min(s + batch, len(feats))
        if done % 160 == 0 or done == len(feats):  # progress
            el = time.perf_counter() - t0
            print(f"  {done}/{len(feats)} tiles, {len(dets)} raw boxes, {el:.0f}s (~{el / done * 1000:.0f} ms/tile)")
    raw = len(dets)
    merged = merge(dets)
    out = write_geojson(merged, OUT / "detections.geojson",
                        {"model": {k: CFG.get(k) for k in ("version", "recipe", "imgsz", "tta", "clahe")},
                         "conf": conf, "raw_boxes": raw, "after_merge": len(merged)}, "yolov8n")
    print(f"{raw} raw boxes -> {len(out)} jessour after merging overlaps -> outputs/detections.geojson")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--image")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--labels", action="store_true", help="hand labels as pseudo-detections (no model)")
    ap.add_argument("--conf", type=float, default=CONF,
                    help="default from models/best_config.json (0.08: ~61%% precision / 64%% recall, 5-fold CV)")
    a = ap.parse_args()
    cv2.setNumThreads(4)
    if a.image:
        one_image(a.image, a.conf)
    elif a.all:
        all_tiles(a.conf)
    elif a.labels:
        from_labels()
    else:
        ap.print_help()
