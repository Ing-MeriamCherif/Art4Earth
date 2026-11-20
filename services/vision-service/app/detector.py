"""Jessr detector: the k-fold YOLOv8n model (ONNX) run with OpenCV DNN, no PyTorch.

Reproduces Ultralytics inference exactly enough to give the same boxes:
  - CLAHE on the L channel (the model was trained on CLAHE images)
  - resize to the 960 px input, RGB, /255
  - test-time augmentation like Ultralytics: scales 1, 0.83 (+ left-right flip), 0.67,
    with the same "clip" of small/large-object outputs at the extreme scales
  - confidence filter + NMS (IoU 0.5, Ultralytics' predict default PREDICT_IOU), max 300 boxes
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


def clahe(bgr: np.ndarray, clip: float = 2.0, grid: int = 8) -> np.ndarray:
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=clip, tileGridSize=(grid, grid)).apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def nms(xyxy: np.ndarray, scores: np.ndarray, iou_thr: float) -> np.ndarray:
    """Greedy NMS identical to torchvision.ops.nms (suppress when IoU > threshold)."""
    order = np.argsort(-scores, kind="stable")
    x0, y0, x1, y1 = xyxy.T
    area = (x1 - x0) * (y1 - y0)
    keep = []
    while order.size:
        i = order[0]
        keep.append(i)
        rest = order[1:]
        iw = np.clip(np.minimum(x1[i], x1[rest]) - np.maximum(x0[i], x0[rest]), 0, None)
        ih = np.clip(np.minimum(y1[i], y1[rest]) - np.maximum(y0[i], y0[rest]), 0, None)
        inter = iw * ih
        order = rest[inter / (area[i] + area[rest] - inter) <= iou_thr]
    return np.array(keep, dtype=int)


@dataclass
class Box:
    x0: float
    y0: float
    x1: float
    y1: float
    confidence: float

    def as_dict(self) -> dict:
        return {k: round(float(v), 2 if k != "confidence" else 4) for k, v in self.__dict__.items()}


class JessrDetector:
    def __init__(self, model_path: Path, config_path: Path):
        self.cfg = json.loads(config_path.read_text()) if config_path.exists() else {}
        self.size = int(self.cfg.get("imgsz", 960))
        self.use_clahe = bool(self.cfg.get("clahe", True))
        self.tta = bool(self.cfg.get("tta", True))
        self.default_conf = float(self.cfg.get("production_conf", 0.08))
        self.name = f"yolov8n-jessr {self.cfg.get('version', 'v?')} ({self.cfg.get('recipe', '?')}, {self.size}px{', TTA' if self.tta else ''})"
        # One static ONNX graph per input size: 960 for the main pass, and the sizes Ultralytics'
        # TTA uses for scales 0.83 / 0.67 (resized then padded up to a multiple of 32: 800, 672).
        self.nets: dict[int, cv2.dnn.Net] = {}
        for size, path in ((self.size, model_path), (800, model_path.with_name("best_800.onnx")),
                           (672, model_path.with_name("best_672.onnx"))):
            if path.exists():
                net = cv2.dnn.readNetFromONNX(str(path))
                net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
                self.nets[size] = net
        if self.tta and not {800, 672} <= self.nets.keys():
            self.tta = False  # TTA graphs missing: plain inference

    def _forward(self, img: np.ndarray) -> np.ndarray:
        """img: float32 RGB in [0, 1], square, size in self.nets."""
        net = self.nets[img.shape[0]]
        net.setInput(img.transpose(2, 0, 1)[None])
        return net.forward()[0]  # (5, N): cx, cy, w, h, score in input pixels

    def _scaled(self, base: np.ndarray, s: float, flip: bool) -> np.ndarray:
        """Ultralytics scale_img: flip, bilinear resize by s, pad right/bottom to a multiple of 32 with 0.447."""
        img = base[:, ::-1] if flip else base
        if s == 1.0:
            return np.ascontiguousarray(img)
        n = int(self.size * s)
        side = math.ceil(n / 32) * 32
        canvas = np.full((side, side, 3), 0.447, np.float32)
        canvas[:n, :n] = cv2.resize(np.ascontiguousarray(img), (n, n), interpolation=cv2.INTER_LINEAR)
        return canvas

    def detect(self, bgr: np.ndarray, conf: float | None = None, iou: float = 0.5, max_det: int = 300) -> tuple[list[Box], float]:
        t0 = time.perf_counter()
        conf = self.default_conf if conf is None else conf
        h, w = bgr.shape[:2]
        img = clahe(bgr) if self.use_clahe else bgr
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        base = cv2.resize(rgb, (self.size, self.size), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255.0
        passes = [(1.0, False), (0.83, True), (0.67, False)] if self.tta else [(1.0, False)]
        outs = []
        for k, (s, flip) in enumerate(passes):
            y = self._forward(self._scaled(base, s, flip)).copy()
            y[:4] /= s  # back to the 960 px frame
            if flip:
                y[0] = self.size - y[0]
            outs.append(y)
        if self.tta:  # same clipping as Ultralytics _clip_augmented (3 detection layers)
            g = sum(4 ** x for x in range(3))
            outs[0] = outs[0][:, : -(outs[0].shape[1] // g)]
            outs[-1] = outs[-1][:, (outs[-1].shape[1] // g) * 4 ** 2:]
        y = np.concatenate(outs, axis=1).T  # (M, 5)
        y = y[y[:, 4] >= conf]
        boxes: list[Box] = []
        if len(y):
            sx, sy = w / self.size, h / self.size
            xyxy = np.stack([y[:, 0] - y[:, 2] / 2, y[:, 1] - y[:, 3] / 2, y[:, 0] + y[:, 2] / 2, y[:, 1] + y[:, 3] / 2], 1)
            for i in nms(xyxy, y[:, 4], iou)[:max_det]:
                a, b, c, e = xyxy[i]
                boxes.append(Box(max(a * sx, 0), max(b * sy, 0), min(c * sx, w), min(e * sy, h), float(y[i, 4])))
        boxes.sort(key=lambda b: -b.confidence)
        return boxes, (time.perf_counter() - t0) * 1000
