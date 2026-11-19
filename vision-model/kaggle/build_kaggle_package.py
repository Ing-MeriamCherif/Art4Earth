"""Build the Kaggle upload folder + the fine-tuning notebook (2 cells: dependencies, logic).

Usage:  ../.venv/bin/python kaggle/build_kaggle_package.py
Output:
  kaggle/upload/jessour-yolo/         -> upload this folder as ONE Kaggle Dataset
      yolo_jessour/ (images, labels, data.yaml)
      yolov8n.pt
  kaggle/jessour-yolo.zip             -> same content zipped (alternative upload)
  kaggle/train_jessour_yolov8.ipynb   -> import this notebook on Kaggle
"""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
K = ROOT / "kaggle"
UP = K / "upload" / "jessour-yolo"

if UP.exists():
    shutil.rmtree(UP)
shutil.copytree(ROOT / "dataset" / "yolo_jessour", UP / "yolo_jessour")
shutil.copy(ROOT / "models" / "yolov8n.pt", UP / "yolov8n.pt")
shutil.make_archive(str(K / "jessour-yolo"), "zip", UP)


def code(s):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": s.strip("\n").splitlines(True)}


DEPS = r'''
# ===================== Mémoire de l'eau: YOLOv8n jessour fine-tuning =====================
# Before Run All (Kaggle side panel):
#   1. Accelerator: GPU T4 x2   (NOT P100: recent PyTorch has no kernels for it)
#   2. Internet: On             (needs phone verification once)
#   3. Add Input -> Datasets -> your "jessour-yolo" dataset
# After the run, download from Output: best.pt, best_config.json, results_summary.csv
# and put them in the project folder models/.
# ==========================================================================================
# CELL 1: dependencies. Kaggle's torch / numpy / opencv are pinned so pip cannot replace
# them (replacing them causes "numpy.dtype size changed" or CUDA mismatches).
import os
os.environ["WANDB_MODE"] = "disabled"      # Kaggle ships wandb: otherwise training asks for an API key
os.environ["WANDB_DISABLED"] = "true"

!pip freeze | grep -iE '^(torch|torchvision|numpy|scipy|pandas|matplotlib|pillow|opencv-python|opencv-python-headless|opencv-contrib-python)==' > /tmp/constraints.txt
!pip install -q "ultralytics>=8.3,<9" -c /tmp/constraints.txt || pip install -q --no-deps "ultralytics>=8.3,<9" ultralytics-thop py-cpuinfo

import torch, ultralytics, cv2, numpy as np
print("ultralytics", ultralytics.__version__, "| torch", torch.__version__, "| numpy", np.__version__, "| cv2", cv2.__version__)
assert torch.cuda.is_available(), "No GPU: set Accelerator to GPU T4 x2 in the side panel"
gpu = torch.cuda.get_device_name(0)
print("GPU:", gpu)
if "P100" in gpu:
    print("WARNING: P100 detected. If training crashes with 'no kernel image', switch to GPU T4 x2.")
torch.zeros(1).cuda()  # fails fast if the GPU is unusable
'''

LOGIC = r'''
# CELL 2: data -> train 4 variants (CLAHE x freeze) -> keep best -> save outputs.
import glob, json, shutil
from pathlib import Path
import cv2, pandas as pd, matplotlib.pyplot as plt
from ultralytics import YOLO, settings

settings.update({k: False for k in ("wandb", "mlflow", "comet", "clearml", "neptune", "dvc", "raytune", "hub") if k in settings})

# ---- 1. locate dataset + base weights (works wherever Kaggle mounts the input)
yamls = glob.glob("/kaggle/input/**/data.yaml", recursive=True)
assert yamls, "data.yaml not found: add the jessour-yolo dataset with 'Add Input'"
SRC = Path(yamls[0]).parent
weights = glob.glob("/kaggle/input/**/yolov8n.pt", recursive=True)
BASE = weights[0] if weights else "yolov8n.pt"   # fallback: Ultralytics downloads it
print("dataset:", SRC, "| base weights:", BASE)

W = Path("/kaggle/working")
DATA = W / "data"

def clahe(bgr, clip=2.0, grid=8):
    # Same as scripts/review/clahe_test.py: CLAHE on the L channel of LAB, colours kept.
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=clip, tileGridSize=(grid, grid)).apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)

# ---- 2. writable copies (/kaggle/input is read-only): raw + CLAHE
for variant in ("raw", "clahe"):
    dst = DATA / variant
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(SRC, dst)
    if variant == "clahe":
        for p in dst.glob("images/*/*.jpg"):
            cv2.imwrite(str(p), clahe(cv2.imread(str(p))), [cv2.IMWRITE_JPEG_QUALITY, 95])
    (dst / "data.yaml").write_text(f"path: {dst}\ntrain: images/train\nval: images/val\nnames:\n  0: jessr\n")
    print(variant, "train", len(list((dst / "images/train").glob("*.jpg"))),
          "val", len(list((dst / "images/val").glob("*.jpg"))))

# ---- 3. train 4 variants. Aerial view: flips both ways + small rotations.
# workers=2 avoids Kaggle shared-memory DataLoader crashes; device=0 avoids notebook DDP issues.
EPOCHS = 50
results = []
for variant in ("raw", "clahe"):
    for freeze in (None, 10):
        name = f"{variant}_freeze{freeze or 0}"
        YOLO(BASE).train(data=str(DATA / variant / "data.yaml"), epochs=EPOCHS, imgsz=640, batch=16,
                         device=0, workers=2, seed=0, deterministic=False, freeze=freeze,
                         flipud=0.5, fliplr=0.5, degrees=10, mosaic=1.0, close_mosaic=10,
                         project=str(W / "runs"), name=name, exist_ok=True, plots=True, verbose=False)
        best = W / "runs" / name / "weights" / "best.pt"
        m = YOLO(str(best)).val(data=str(DATA / variant / "data.yaml"), imgsz=640, device=0,
                                split="val", plots=False, verbose=False,
                                project=str(W / "runs" / "val"), name=name, exist_ok=True)  # no val2, val3... on re-runs
        r = {"run": name, "clahe": variant == "clahe", "freeze": freeze or 0,
             "mAP50": round(float(m.box.map50), 4), "mAP50-95": round(float(m.box.map), 4),
             "precision": round(float(m.box.mp), 4), "recall": round(float(m.box.mr), 4),
             "weights": str(best)}
        print(r)
        results.append(r)

# ---- 4. keep the best run (mAP50-95, then mAP50)
df = pd.DataFrame(results).sort_values(["mAP50-95", "mAP50"], ascending=False)
print(df.drop(columns="weights").to_string(index=False))
df.to_csv(W / "results_summary.csv", index=False)
best = df.iloc[0].to_dict()
shutil.copy(best["weights"], W / "best.pt")
cfg = {k: best[k] for k in ("run", "clahe", "freeze", "mAP50", "mAP50-95", "precision", "recall")}
cfg.update({"imgsz": 640, "base": "yolov8n.pt", "epochs": EPOCHS, "suggested_conf": 0.25})
(W / "best_config.json").write_text(json.dumps(cfg, indent=2, default=str))
print(json.dumps(cfg, indent=2, default=str))

# ---- 5. predictions on the validation tiles (a plotting error must not block step 6)
try:
    variant = "clahe" if best["clahe"] else "raw"
    val_imgs = sorted((DATA / variant / "images/val").glob("*.jpg"))[:8]
    preds = YOLO(str(W / "best.pt")).predict([str(p) for p in val_imgs], imgsz=640, conf=0.25,
                                             device=0, verbose=False, save=False)
    fig, axes = plt.subplots(2, 4, figsize=(20, 10))
    for ax in axes.flat:
        ax.axis("off")
    for ax, p in zip(axes.flat, preds):
        ax.imshow(p.plot()[:, :, ::-1]); ax.set_title(f"{Path(p.path).stem}: {len(p.boxes)} jessr")
    plt.tight_layout(); plt.savefig(W / "val_predictions.jpg", dpi=80); plt.show(); plt.close("all")
except Exception as e:
    print("preview skipped:", e)

# ---- 6. everything in one zip (curves, confusion matrices, all runs). Written next to
# runs/, not inside it, so the zip never includes itself.
(W / "runs_all.zip").unlink(missing_ok=True)
shutil.make_archive(str(W / "runs_all"), "zip", W / "runs")
print("Outputs:", sorted(p.name for p in W.iterdir() if p.name != ".virtual_documents"))
print("DONE: download best.pt, best_config.json, results_summary.csv (and val_predictions.jpg)")
'''

cells = [code(DEPS), code(LOGIC)]
nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                   "language_info": {"name": "python"}},
      "nbformat": 4, "nbformat_minor": 5}
(K / "train_jessour_yolov8.ipynb").write_text(json.dumps(nb, indent=1, ensure_ascii=False))
print("upload folder:", UP)
print("zip:", K / "jessour-yolo.zip")
print("notebook:", K / "train_jessour_yolov8.ipynb", f"({len(cells)} cells)")
