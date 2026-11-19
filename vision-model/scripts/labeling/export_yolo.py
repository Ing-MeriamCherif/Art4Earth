"""Export the labelled tiles as a YOLOv8 dataset (train/val split) + zip.

Includes tiles with boxes and tiles confirmed empty (background). Skipped tiles
(structures visible but not boxed) are left out so they don't teach the model
that dikes are background.

Usage: ../.venv/bin/python scripts/labeling/export_yolo.py
Output: dataset/yolo_jessour/ and dataset/yolo_jessour.zip
"""
import json
import random
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LB = ROOT / "dataset" / "labeling"
OUT = ROOT / "dataset" / "yolo_jessour"

done = json.load(open(LB / "done.json"))
skipped = json.load(open(LB / "skipped.json")) if (LB / "skipped.json").exists() else {}
items = []
for f in done:
    lab = LB / "labels" / f"{Path(f).stem}.txt"
    if f in skipped or not lab.exists():
        continue
    n = len([l for l in lab.read_text().splitlines() if l.strip()])
    items.append((f, lab, n))

pos = [i for i in items if i[2] > 0]
neg = [i for i in items if i[2] == 0]
random.seed(0)
random.shuffle(pos)
random.shuffle(neg)
n_val_pos = max(1, round(len(pos) * 0.2))
n_val_neg = max(1, round(len(neg) * 0.2))
split = {"val": pos[:n_val_pos] + neg[:n_val_neg], "train": pos[n_val_pos:] + neg[n_val_neg:]}

if OUT.exists():
    shutil.rmtree(OUT)
for s, its in split.items():
    (OUT / "images" / s).mkdir(parents=True)
    (OUT / "labels" / s).mkdir(parents=True)
    for f, lab, _ in its:
        shutil.copy(ROOT / "dataset" / "highres" / f, OUT / "images" / s / Path(f).name)
        shutil.copy(lab, OUT / "labels" / s / lab.name)
(OUT / "data.yaml").write_text("path: .\ntrain: images/train\nval: images/val\nnames:\n  0: jessr\n")
shutil.make_archive(str(OUT), "zip", OUT)
for s, its in split.items():
    print(f"{s}: {len(its)} tiles, {sum(i[2] for i in its)} boxes, {sum(1 for i in its if i[2] == 0)} background")
print(f"skipped (excluded): {len(skipped)}")
