"""Build kaggle/kfold_jessour_yolov8.ipynb: 5-fold CV of 3 training recipes, honest out-of-fold
precision / recall, threshold optimisation, then the best recipe retrained on all 43 tiles.

Usage:  ../.venv/bin/python kaggle/build_kfold_notebook.py
Uses the same Kaggle dataset as before (jessour-yolo: yolo_jessour/ + yolov8n.pt).
Outputs on Kaggle (/kaggle/working): best.pt, best_config.json, kfold_summary.csv,
oof_predictions.csv (input of pipeline/rescore.py), fold_models/fold{k}.pt
"""
import json
from pathlib import Path

K = Path(__file__).resolve().parent


def code(s):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": s.strip("\n").splitlines(True)}


DEPS = r'''
# ============ Mémoire de l'eau: K-FOLD tuning of the jessour detector (YOLOv8) ============
# Side panel before Run All: Accelerator = GPU T4 x2 | Internet = On | Add Input = jessour-yolo dataset
# Runtime on a T4: ~40-50 min (3 recipes x 5 folds + 1 final training).
# Download at the end: best.pt, best_config.json, kfold_summary.csv, oof_predictions.csv
# ===========================================================================================
# CELL 1: dependencies (Kaggle's torch / numpy / opencv pinned so pip cannot replace them)
import os
os.environ["WANDB_MODE"] = "disabled"; os.environ["WANDB_DISABLED"] = "true"
!pip freeze | grep -iE '^(torch|torchvision|numpy|scipy|pandas|matplotlib|pillow|opencv-python|opencv-python-headless|opencv-contrib-python)==' > /tmp/constraints.txt
!pip install -q "ultralytics>=8.3,<9" -c /tmp/constraints.txt || pip install -q --no-deps "ultralytics>=8.3,<9" ultralytics-thop py-cpuinfo
import torch, ultralytics
print("ultralytics", ultralytics.__version__, "| torch", torch.__version__)
assert torch.cuda.is_available(), "No GPU: set Accelerator to GPU T4 x2"
print("GPU:", torch.cuda.get_device_name(0)); torch.zeros(1).cuda()
'''

LOGIC = r'''
# CELL 2: 5-fold CV of 3 recipes -> out-of-fold precision/recall -> thresholds -> final model
import glob, json, os, random, shutil, time
from pathlib import Path
import cv2, numpy as np, pandas as pd
from ultralytics import YOLO, settings
settings.update({k: False for k in ("wandb", "mlflow", "comet", "clearml", "neptune", "dvc", "raytune", "hub") if k in settings})

import torch
W, K, SEED = Path(os.environ.get("WORK_DIR", "/kaggle/working")), 5, 0
INPUT = os.environ.get("INPUT_DIR", "/kaggle/input")
DEVICE = 0 if torch.cuda.is_available() else "cpu"
SMOKE = os.environ.get("SMOKE") == "1"          # local syntax/flow test only: tiny run on CPU
yamls = glob.glob(f"{INPUT}/**/data.yaml", recursive=True)
assert yamls, "data.yaml not found: add the jessour-yolo dataset with 'Add Input'"
SRC = Path(yamls[0]).parent
w8n = glob.glob(f"{INPUT}/**/yolov8n.pt", recursive=True)
BASE = {"yolov8n": w8n[0] if w8n else "yolov8n.pt", "yolov8s": "yolov8s.pt"}  # yolov8s downloads (Internet on)

# Recipes compared by CV. Thin dikes are only a few pixels wide: 960 px gives them more pixels.
RECIPES = {
    "n640": dict(base="yolov8n", imgsz=640, batch=16),
    "n960": dict(base="yolov8n", imgsz=960, batch=8),
    "s960": dict(base="yolov8s", imgsz=960, batch=8),
}
EPOCHS = 100
if SMOKE:
    RECIPES = {"n640": dict(base="yolov8n", imgsz=320, batch=4)}; EPOCHS = 1; K = 2
COMMON = dict(epochs=EPOCHS, freeze=10, optimizer="auto", cos_lr=True, warmup_epochs=3,
              flipud=0.5, fliplr=0.5, degrees=0.0,       # aerial view: flips ok; rotation would loosen boxes
              translate=0.1, scale=0.5, mosaic=1.0, close_mosaic=15, mixup=0.1,
              hsv_h=0.01, hsv_s=0.5, hsv_v=0.3,
              workers=2, device=DEVICE, seed=SEED, deterministic=False,
              val=False, plots=False, verbose=False, exist_ok=True)  # val=False: no epoch picked on the fold

def clahe(bgr, clip=2.0, grid=8):          # same preprocessing as training v1 and pipeline/detect.py
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=clip, tileGridSize=(grid, grid)).apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)

def reset(p):
    if p.exists(): shutil.rmtree(p)
    p.mkdir(parents=True)
    return p

# ---- 1. all 43 tiles in one pool (CLAHE applied once)
ALL = W / "all"; reset(ALL / "images"); reset(ALL / "labels")
for split in ("train", "val"):
    for p in (SRC / "images" / split).glob("*.jpg"):
        cv2.imwrite(str(ALL / "images" / p.name), clahe(cv2.imread(str(p))), [cv2.IMWRITE_JPEG_QUALITY, 95])
        shutil.copy(SRC / "labels" / split / f"{p.stem}.txt", ALL / "labels" / f"{p.stem}.txt")
stems = sorted(p.stem for p in (ALL / "images").glob("*.jpg"))

def load_gt(s):
    rows = [list(map(float, l.split()))[1:] for l in (ALL / "labels" / f"{s}.txt").read_text().splitlines() if l.strip()]
    return np.array([[(cx - w / 2) * 640, (cy - h / 2) * 640, (cx + w / 2) * 640, (cy + h / 2) * 640]
                     for cx, cy, w, h in rows]).reshape(-1, 4)
gt = {s: load_gt(s) for s in stems}

# ---- 2. folds, stratified: positive and background tiles spread evenly
pos = [s for s in stems if len(gt[s])]; neg = [s for s in stems if not len(gt[s])]
rng = random.Random(SEED); rng.shuffle(pos); rng.shuffle(neg)
fold_of = {s: i % K for i, s in enumerate(pos)}
fold_of.update({s: (i + 2) % K for i, s in enumerate(neg)})
for k in range(K):
    v = [s for s in stems if fold_of[s] == k]
    print(f"fold {k}: {len(v)} tiles, {sum(len(gt[s]) for s in v)} dikes")

def make_fold(k, everything=False):
    d = W / "folds" / ("all" if everything else f"fold{k}")
    for split in ("train", "val"):
        reset(d / "images" / split); reset(d / "labels" / split)
        ss = stems if everything else [s for s in stems if (fold_of[s] == k) == (split == "val")]
        for s in ss:
            os.symlink(ALL / "images" / f"{s}.jpg", d / "images" / split / f"{s}.jpg")
            os.symlink(ALL / "labels" / f"{s}.txt", d / "labels" / split / f"{s}.txt")
    (d / "data.yaml").write_text(f"path: {d}\ntrain: images/train\nval: images/val\nnames:\n  0: jessr\n")
    return d

# ---- 3. honest metrics: greedy IoU matching + AP + operating points
def iou_matrix(a, b):
    ix = np.clip(np.minimum(a[:, None, 2], b[None, :, 2]) - np.maximum(a[:, None, 0], b[None, :, 0]), 0, None)
    iy = np.clip(np.minimum(a[:, None, 3], b[None, :, 3]) - np.maximum(a[:, None, 1], b[None, :, 1]), 0, None)
    inter = ix * iy
    area = lambda x: (x[:, 2] - x[:, 0]) * (x[:, 3] - x[:, 1])
    return inter / (area(a)[:, None] + area(b)[None, :] - inter + 1e-9)

def match(boxes, gts, thr):                      # boxes sorted by confidence, highest first
    tp = np.zeros(len(boxes), bool)
    if not len(boxes) or not len(gts): return tp
    ious, free = iou_matrix(boxes, gts), np.ones(len(gts), bool)
    for i in range(len(boxes)):
        cand = np.where(free, ious[i], -1); j = cand.argmax()
        if cand[j] >= thr: tp[i], free[j] = True, False
    return tp

def pr_curve(conf, tp, n_gt):
    if not len(conf): return 0.0, np.array([]), np.array([]), np.array([])
    o = np.argsort(-conf); tp, c = tp[o], conf[o]
    ctp, cfp = np.cumsum(tp), np.cumsum(~tp)
    rec, prec = ctp / max(n_gt, 1), ctp / np.maximum(ctp + cfp, 1)
    mrec = np.concatenate([[0], rec, [1]]); mpre = np.concatenate([[1], prec, [0]])
    mpre = np.maximum.accumulate(mpre[::-1])[::-1]
    i = np.where(mrec[1:] != mrec[:-1])[0]
    return float(np.sum((mrec[i + 1] - mrec[i]) * mpre[i + 1])), c, prec, rec

def operating_points(c, prec, rec):
    if not len(c): return {}, {}
    f1 = 2 * prec * rec / np.maximum(prec + rec, 1e-9); i = int(f1.argmax())
    best = {"conf": float(c[i]), "precision": float(prec[i]), "recall": float(rec[i]), "f1": float(f1[i])}
    ok = np.where(prec >= 0.75)[0]
    p75 = {}
    if len(ok):
        j = int(ok[rec[ok].argmax()])
        p75 = {"conf": float(c[j]), "precision": float(prec[j]), "recall": float(rec[j])}
    return best, p75

# ---- 4. k-fold loop: train on 4 folds, predict the held-out fold (plain + TTA)
rows, t_start = [], time.time()
for name, R in RECIPES.items():
    for k in range(K):
        t0 = time.time()
        d = make_fold(k)
        YOLO(BASE[R["base"]]).train(data=str(d / "data.yaml"), imgsz=R["imgsz"], batch=R["batch"],
                                    project=str(W / "kfold_runs"), name=f"{name}_f{k}", **COMMON)
        m = YOLO(str(W / "kfold_runs" / f"{name}_f{k}" / "weights" / "last.pt"))
        val = [s for s in stems if fold_of[s] == k]
        for tta in (False, True):
            res = m.predict([str(ALL / "images" / f"{s}.jpg") for s in val], imgsz=R["imgsz"], conf=0.01,
                            iou=0.5, augment=tta, device=DEVICE, verbose=False)
            for s, r in zip(val, res):
                b, c = r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy()
                o = np.argsort(-c); b, c = b[o], c[o]
                t50, t30 = match(b, gt[s], 0.5), match(b, gt[s], 0.3)
                for bb, cc, a5, a3 in zip(b, c, t50, t30):
                    rows.append({"recipe": name, "tta": tta, "fold": k, "tile": s,
                                 "x0": bb[0], "y0": bb[1], "x1": bb[2], "y1": bb[3],
                                 "conf": float(cc), "tp50": bool(a5), "tp30": bool(a3)})
        print(f"{name} fold {k}: {time.time() - t0:.0f}s (total {(time.time() - t_start) / 60:.1f} min)")

oof = pd.DataFrame(rows)
oof.to_csv(W / "oof_predictions.csv", index=False)
pd.DataFrame([{"tile": s, "fold": fold_of[s], "x0": b[0], "y0": b[1], "x1": b[2], "y1": b[3]}
              for s in stems for b in gt[s]]).to_csv(W / "gt_boxes.csv", index=False)
N_GT = sum(len(v) for v in gt.values())

# ---- 5. summary per recipe x TTA: fold AP mean +- std, pooled OOF operating points
summary = []
for (name, tta), g in oof.groupby(["recipe", "tta"]):
    fold_ap = []
    for k in range(K):
        gk = g[g.fold == k]
        n_gt_k = sum(len(gt[s]) for s in stems if fold_of[s] == k)
        fold_ap.append(pr_curve(gk.conf.values, gk.tp50.values, n_gt_k)[0])
    ap50, c, p, r = pr_curve(g.conf.values, g.tp50.values, N_GT)
    best, p75 = operating_points(c, p, r)
    ap30, c3, p3, r3 = pr_curve(g.conf.values, g.tp30.values, N_GT)
    best30, _ = operating_points(c3, p3, r3)
    summary.append({"recipe": name, "tta": tta, "AP50_mean": np.mean(fold_ap), "AP50_std": np.std(fold_ap),
                    "AP50_pooled": ap50, "AP30_pooled": ap30,
                    "bestF1_conf": best.get("conf"), "bestF1_P": best.get("precision"), "bestF1_R": best.get("recall"),
                    "bestF1": best.get("f1"), "P75_conf": p75.get("conf"), "P75_R": p75.get("recall"),
                    "bestF1_iou30_P": best30.get("precision"), "bestF1_iou30_R": best30.get("recall")})
summ = pd.DataFrame(summary).sort_values("AP50_mean", ascending=False)
summ.to_csv(W / "kfold_summary.csv", index=False)
pd.set_option("display.width", 250)
print(summ.round(3).to_string(index=False))

# ---- 6. best recipe retrained on all 43 tiles (same fixed number of epochs, no tuning on val)
top = summ.iloc[0].to_dict(); R = RECIPES[top["recipe"]]
d = make_fold(0, everything=True)
YOLO(BASE[R["base"]]).train(data=str(d / "data.yaml"), imgsz=R["imgsz"], batch=R["batch"],
                            project=str(W / "kfold_runs"), name="final_all", **COMMON)
shutil.copy(W / "kfold_runs" / "final_all" / "weights" / "last.pt", W / "best.pt")
reset(W / "fold_models")
for k in range(K):
    shutil.copy(W / "kfold_runs" / f"{top['recipe']}_f{k}" / "weights" / "last.pt", W / "fold_models" / f"fold{k}.pt")

clean = lambda v: None if v is None or (isinstance(v, float) and np.isnan(v)) else (bool(v) if isinstance(v, (bool, np.bool_)) else (float(v) if isinstance(v, (float, np.floating)) else v))
cfg = {"version": "kfold-v2", "recipe": top["recipe"], "base": R["base"], "imgsz": R["imgsz"], "tta": bool(top["tta"]),
       "clahe": True, "freeze": 10, "epochs": EPOCHS, "folds": K,
       "cv": {k: clean(v) for k, v in top.items() if k not in ("recipe", "tta")},
       "suggested_conf": clean(top["bestF1_conf"]), "conf_precision75": clean(top["P75_conf"])}
(W / "best_config.json").write_text(json.dumps(cfg, indent=2))
print(json.dumps(cfg, indent=2))
shutil.make_archive(str(W / "kfold_runs_all"), "zip", W / "kfold_runs")
print(f"DONE in {(time.time() - t_start) / 60:.0f} min: download best.pt, best_config.json, "
      "kfold_summary.csv, oof_predictions.csv, gt_boxes.csv")
'''

nb = {"cells": [code(DEPS), code(LOGIC)],
      "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                   "language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 5}
(K / "kfold_jessour_yolov8.ipynb").write_text(json.dumps(nb, indent=1, ensure_ascii=False))
print("notebook:", K / "kfold_jessour_yolov8.ipynb")
