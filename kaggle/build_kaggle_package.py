"""Build the Kaggle upload folder + the fine-tuning notebook.

Usage:  .venv/bin/python kaggle/build_kaggle_package.py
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


def md(s):
    return {"cell_type": "markdown", "metadata": {}, "source": s.strip("\n").splitlines(True)}


def code(s):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": s.strip("\n").splitlines(True)}


cells = [
    md("""
# Mémoire de l'eau: fine-tune YOLOv8n to detect jessour

**Before you run (Kaggle side panel → Session options):**
1. **Accelerator: GPU T4 ×2** (not P100: recent PyTorch builds no longer support the P100, you get *"no kernel image is available"*).
2. **Internet: On** (needed for `pip install ultralytics`). Kaggle asks for phone verification once.
3. **Add Input → Datasets → your `jessour-yolo` dataset** (the folder `kaggle/upload/jessour-yolo/` or `kaggle/jessour-yolo.zip`).

Then **Run All**. It trains 4 variants (with/without CLAHE × with/without `freeze=10`), 50 epochs each at 640 px,
keeps the best by mAP50-95, and writes `/kaggle/working/best.pt` + `best_config.json`.
Total time on a T4: about 10–20 minutes (only 43 images).

**After the run:** Output tab → download `best.pt`, `best_config.json` and `results_summary.csv`,
and put them in the project folder `models/`.
"""),
    md("## 1. Install Ultralytics without breaking Kaggle's PyTorch / NumPy"),
    code("""
import os
# Kaggle images ship wandb: without this, Ultralytics stops and asks for a W&B API key.
os.environ["WANDB_MODE"] = "disabled"
os.environ["WANDB_DISABLED"] = "true"

# Pin the packages Kaggle already has, so pip does not replace torch / numpy / opencv
# (replacing them is the usual cause of "numpy.dtype size changed" or CUDA mismatches).
!pip freeze | grep -iE '^(torch|torchvision|numpy|scipy|pandas|matplotlib|pillow|opencv-python|opencv-python-headless|opencv-contrib-python)==' > /tmp/constraints.txt
!cat /tmp/constraints.txt
!pip install -q "ultralytics>=8.3,<9" -c /tmp/constraints.txt || pip install -q --no-deps "ultralytics>=8.3,<9" ultralytics-thop py-cpuinfo
"""),
    code("""
import torch, ultralytics, cv2, numpy as np
print("ultralytics", ultralytics.__version__, "| torch", torch.__version__, "| numpy", np.__version__, "| cv2", cv2.__version__)
assert torch.cuda.is_available(), "No GPU: set Accelerator to GPU T4 x2 in the side panel"
gpu = torch.cuda.get_device_name(0)
print("GPU:", gpu)
if "P100" in gpu:
    print("WARNING: P100 detected. If training crashes with 'no kernel image', switch to GPU T4 x2.")
torch.zeros(1).cuda()  # fails fast if the GPU is unusable

from ultralytics import settings
settings.update({k: False for k in ("wandb", "mlflow", "comet", "clearml", "neptune", "dvc", "raytune", "hub") if k in settings})
"""),
    md("## 2. Find the dataset and build a raw copy + a CLAHE copy"),
    code("""
import glob, json, shutil
from pathlib import Path

yamls = glob.glob("/kaggle/input/**/data.yaml", recursive=True)
assert yamls, "data.yaml not found: add the jessour-yolo dataset with 'Add Input'"
SRC = Path(yamls[0]).parent
print("dataset:", SRC)
weights = glob.glob("/kaggle/input/**/yolov8n.pt", recursive=True)
BASE = weights[0] if weights else "yolov8n.pt"   # fallback: Ultralytics downloads it
print("base weights:", BASE)

W = Path("/kaggle/working")
DATA = W / "data"

def clahe(bgr, clip=2.0, grid=8):
    # Same function as scripts/review/clahe_test.py (L channel of LAB, colours kept).
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=clip, tileGridSize=(grid, grid)).apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)

for variant in ("raw", "clahe"):
    dst = DATA / variant
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(SRC, dst)   # /kaggle/input is read-only, work on a copy
    if variant == "clahe":
        for p in dst.glob("images/*/*.jpg"):
            cv2.imwrite(str(p), clahe(cv2.imread(str(p))), [cv2.IMWRITE_JPEG_QUALITY, 95])
    (dst / "data.yaml").write_text(
        f"path: {dst}\\ntrain: images/train\\nval: images/val\\nnames:\\n  0: jessr\\n")
    n_tr = len(list((dst / "images/train").glob("*.jpg")))
    n_va = len(list((dst / "images/val").glob("*.jpg")))
    print(variant, "train", n_tr, "val", n_va)
"""),
    md("""
## 3. Train the 4 variants

Augmentation: vertical + horizontal flips (aerial view, no "up"), small rotations, mosaic.
`workers=2` avoids Kaggle's shared-memory DataLoader crashes; `device=0` avoids multi-GPU DDP problems in notebooks.
"""),
    code("""
from ultralytics import YOLO

EPOCHS = 50
results = []
for variant in ("raw", "clahe"):
    for freeze in (None, 10):
        name = f"{variant}_freeze{freeze or 0}"
        model = YOLO(BASE)
        model.train(data=str(DATA / variant / "data.yaml"), epochs=EPOCHS, imgsz=640, batch=16,
                    device=0, workers=2, seed=0, deterministic=False, freeze=freeze,
                    flipud=0.5, fliplr=0.5, degrees=10, mosaic=1.0, close_mosaic=10,
                    project=str(W / "runs"), name=name, exist_ok=True, plots=True, verbose=False)
        best = W / "runs" / name / "weights" / "best.pt"
        m = YOLO(str(best)).val(data=str(DATA / variant / "data.yaml"), imgsz=640, device=0,
                                split="val", plots=False, verbose=False)
        r = {"run": name, "clahe": variant == "clahe", "freeze": freeze or 0,
             "mAP50": round(float(m.box.map50), 4), "mAP50-95": round(float(m.box.map), 4),
             "precision": round(float(m.box.mp), 4), "recall": round(float(m.box.mr), 4),
             "weights": str(best)}
        print(r)
        results.append(r)
"""),
    md("## 4. Keep the best run and save the outputs"),
    code("""
import pandas as pd
df = pd.DataFrame(results).sort_values(["mAP50-95", "mAP50"], ascending=False)
display(df)
df.to_csv(W / "results_summary.csv", index=False)
best = df.iloc[0].to_dict()
shutil.copy(best["weights"], W / "best.pt")
cfg = {k: best[k] for k in ("run", "clahe", "freeze", "mAP50", "mAP50-95", "precision", "recall")}
cfg.update({"imgsz": 640, "base": "yolov8n.pt", "epochs": EPOCHS, "suggested_conf": 0.25})
(W / "best_config.json").write_text(json.dumps(cfg, indent=2))
print(json.dumps(cfg, indent=2))
"""),
    md("## 5. Look at predictions on the validation tiles"),
    code("""
import matplotlib.pyplot as plt
variant = "clahe" if best["clahe"] else "raw"
val_imgs = sorted((DATA / variant / "images/val").glob("*.jpg"))
model = YOLO(str(W / "best.pt"))
preds = model.predict([str(p) for p in val_imgs], imgsz=640, conf=0.25, device=0, verbose=False)
fig, axes = plt.subplots(2, 4, figsize=(20, 10))
for ax, p in zip(axes.flat, preds):
    ax.imshow(p.plot()[:, :, ::-1]); ax.set_title(f"{Path(p.path).stem}: {len(p.boxes)} jessr"); ax.axis("off")
plt.tight_layout(); plt.savefig(W / "val_predictions.jpg", dpi=80); plt.show()
"""),
    code("""
# Everything in one zip (training curves, confusion matrix, all 4 runs) in case you want it.
shutil.make_archive(str(W / "runs_all"), "zip", W / "runs")
print(sorted(p.name for p in W.iterdir()))
"""),
]

nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                   "language_info": {"name": "python"}},
      "nbformat": 4, "nbformat_minor": 5}
(K / "train_jessour_yolov8.ipynb").write_text(json.dumps(nb, indent=1, ensure_ascii=False))
print("upload folder:", UP)
print("zip:", K / "jessour-yolo.zip")
print("notebook:", K / "train_jessour_yolov8.ipynb")
