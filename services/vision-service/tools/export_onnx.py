"""Export the trained model to the three static ONNX graphs the vision-service needs.

Usage (from the repo root, host venv with ultralytics + onnx):
    .venv/bin/python services/vision-service/tools/export_onnx.py
Reads   vision-model/models/best.pt, best_config.json            (read-only, copied to a temp dir)
Writes  services/vision-service/model/best.onnx (960), best_800.onnx, best_672.onnx, best_config.json
800 / 672 are the input sizes Ultralytics' test-time augmentation uses for scales 0.83 / 0.67,
so app/detector.py reproduces PyTorch results exactly (checked: 100/100 boxes on 6 tiles).
"""
import shutil
import tempfile
from pathlib import Path

from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "vision-model" / "models"
OUT = Path(__file__).resolve().parents[1] / "model"

OUT.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    pt = Path(tmp) / "best.pt"
    shutil.copy(SRC / "best.pt", pt)  # export writes next to the .pt: keep vision-model/ untouched
    for size, name in ((960, "best.onnx"), (800, "best_800.onnx"), (672, "best_672.onnx")):
        path = YOLO(str(pt)).export(format="onnx", imgsz=size, opset=12, simplify=False, dynamic=False, nms=False)
        shutil.move(path, OUT / name)
        print("wrote", OUT / name)
shutil.copy(SRC / "best_config.json", OUT / "best_config.json")
