"""vision-service (FastAPI, :8000)

  GET  /health            liveness + Kafka worker state
  GET  /model             model card (recipe, CV metrics, threshold)
  POST /detect            synchronous detection on one uploaded image (multipart "image")
  GET  /crops/{id}.jpg    image of each catalogued jessr (pipeline output, read-only mount)
  GET  /art/{name}        NDVI art layers for the "Mémoire" page
Kafka worker (group vision-service): jessour.analysis.requested (an approved zone) -> fetch the zone's
satellite image (app/imagery.py) -> detect -> georeference each box -> jessour.analysis.completed
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from .detector import JessrDetector
from .imagery import SOURCE as IMAGERY, ZoneImage

log = logging.getLogger("vision-service")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

ROOT = Path(__file__).resolve().parents[1]
MODEL = Path(os.environ.get("MODEL_PATH", ROOT / "model" / "best.onnx"))
CONFIG = Path(os.environ.get("MODEL_CONFIG", ROOT / "model" / "best_config.json"))
CROPS = Path(os.environ.get("CROPS_DIR", "/data/outputs/crops"))
ART = Path(os.environ.get("ART_DIR", ROOT / "static" / "art"))
BROKERS = os.environ.get("KAFKA_BROKERS", "localhost:9092")
T_REQUESTED, T_COMPLETED = "jessour.analysis.requested", "jessour.analysis.completed"
MAX_BYTES = 2 * 1024 * 1024
MAX_SIDE = 2048

detector = JessrDetector(MODEL, CONFIG)
state = {"kafka": False, "jobs_done": 0, "jobs_failed": 0}


def decode(data: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not a readable JPEG/PNG/WebP image")
    h, w = img.shape[:2]
    if max(h, w) > MAX_SIDE:
        k = MAX_SIDE / max(h, w)
        img = cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
    return img


async def kafka_worker(stop: asyncio.Event):
    from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

    while not stop.is_set():
        consumer = producer = None
        try:
            consumer = AIOKafkaConsumer(
                T_REQUESTED, bootstrap_servers=BROKERS, group_id="vision-service", auto_offset_reset="earliest",
                enable_auto_commit=True, max_partition_fetch_bytes=4 * 1024 * 1024, fetch_max_bytes=8 * 1024 * 1024,
            )
            producer = AIOKafkaProducer(bootstrap_servers=BROKERS, compression_type="gzip", acks="all")
            await consumer.start()
            await producer.start()
            state["kafka"] = True
            log.info("kafka worker consuming %s", T_REQUESTED)
            async for msg in consumer:
                ev = json.loads(msg.value)
                zone = ev.get("zone")
                out = {"jobId": ev["jobId"], "zone": zone, "detections": [], "width": 0, "height": 0,
                       "model": detector.name, "inferenceMs": 0, "imagery": IMAGERY,
                       "budgetTnd": ev.get("budgetTnd"),  # passed through for signaux-service's budget plan
                       "completedAt": ""}
                try:
                    if not zone:
                        raise ValueError("job without zone (old upload format)")
                    tile = await asyncio.to_thread(ZoneImage, float(zone["lat"]), float(zone["lon"]))
                    img = tile.image
                    boxes, ms = await asyncio.to_thread(detector.detect, img, float(ev.get("conf", detector.default_conf)))
                    out.update(status="done", detections=[tile.georeference(b.as_dict()) for b in boxes],
                               width=img.shape[1], height=img.shape[0], inferenceMs=round(ms))
                    state["jobs_done"] += 1
                except Exception as e:  # a bad image fails the job, never the worker
                    out.update(status="failed", error=str(e)[:300])
                    state["jobs_failed"] += 1
                out["completedAt"] = datetime.now(timezone.utc).isoformat()
                await producer.send_and_wait(T_COMPLETED, json.dumps(out).encode(), key=ev["jobId"].encode())
                log.info("job %s: %s, %d detection(s)", ev["jobId"], out["status"], len(out["detections"]))
                if stop.is_set():
                    break
        except Exception as e:
            state["kafka"] = False
            log.warning("kafka not ready (%s), retry in 5 s", e)
            await asyncio.sleep(5)
        finally:
            for c in (consumer, producer):
                if c is not None:
                    try:
                        await c.stop()
                    except Exception:
                        pass


@asynccontextmanager
async def lifespan(_: FastAPI):
    stop = asyncio.Event()
    task = asyncio.create_task(kafka_worker(stop))
    yield
    stop.set()
    task.cancel()


app = FastAPI(title="vision-service", version="2.0", lifespan=lifespan)

# Service-to-service authentication: every request must carry INTERNAL_TOKEN (infra/.env, git-ignored) in the
# x-internal-token header; only /health is exempt (Docker healthcheck). Fails closed when the token is missing.
INTERNAL_TOKEN = os.environ.get("INTERNAL_TOKEN", "").encode()
if len(INTERNAL_TOKEN) < 32:
    log.error("INTERNAL_TOKEN missing or shorter than 32 characters: every request will be refused")


@app.middleware("http")
async def internal_only(request: Request, call_next):
    if request.url.path == "/health":
        return await call_next(request)
    given = request.headers.get("x-internal-token", "").encode()
    if len(INTERNAL_TOKEN) < 32 or not hmac.compare_digest(given, INTERNAL_TOKEN):
        return JSONResponse({"statusCode": 401, "message": "internal token required"}, status_code=401)
    return await call_next(request)



@app.get("/health")
def health():
    return {"service": "vision-service", "status": "ok" if state["kafka"] else "degraded", "kafka": state["kafka"],
            "model": detector.name, "jobs_done": state["jobs_done"], "jobs_failed": state["jobs_failed"]}


@app.get("/model")
def model_card():
    c = detector.cfg
    return {"name": detector.name, "recipe": c.get("recipe"), "imgsz": detector.size, "tta": detector.tta,
            "clahe": detector.use_clahe, "default_conf": detector.default_conf, "folds": c.get("folds"),
            "cv": c.get("cv"), "production_metrics": c.get("production_metrics_conf_0.08"),
            "runtime": "ONNX (OpenCV DNN), CPU"}


@app.post("/detect")
async def detect(image: UploadFile = File(...), conf: float = Query(None, ge=0.01, le=0.95)):
    data = await image.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "image larger than 2 MB")
    try:
        img = decode(data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    boxes, ms = await asyncio.to_thread(detector.detect, img, conf)
    return {"model": detector.name, "width": img.shape[1], "height": img.shape[0], "inferenceMs": round(ms),
            "detections": [b.as_dict() for b in boxes]}


def _safe_file(base: Path, name: str) -> Path:
    p = (base / name).resolve()
    if base.resolve() not in p.parents or not p.is_file():
        raise HTTPException(404, "not found")
    return p


@app.get("/crops/{name}")
def crop(name: str):
    if not (name.startswith("J") and name.endswith(".jpg") and name[1:-4].isdigit()):
        raise HTTPException(400, "crop name looks like J0001.jpg")
    return FileResponse(_safe_file(CROPS, name), media_type="image/jpeg")


@app.get("/art/{name}")
def art(name: str):
    if not name.replace("_", "").replace(".", "").isalnum():
        raise HTTPException(400, "bad name")
    return FileResponse(_safe_file(ART, name))
