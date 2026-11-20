"""signaux-service (FastAPI, :8001): the supervisor of the vision model.

  GET  /health          liveness + Kafka worker state + data loaded
  GET  /zone?lat=&lon=&budget=  zone signals + verdict (go / caution / no_go), before any detection (budget in TND)
  POST /dikes           dike signals for a list of georeferenced detections (same as the Kafka worker)
  GET  /trust           the pipeline's trust report (green / orange / red per check)
Kafka worker (group signaux-service): jessour.analysis.completed -> score each dike -> jessour.signals.completed

Data: outputs of the signaux batch pipeline (repo folder signaux/, mounted read-only at SIGNAUX_DIR).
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

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from .signals import Data, dike_signals, zone_signals

log = logging.getLogger("signaux-service")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

# Docker sets SIGNAUX_DIR; locally, default to the repo's signaux/ folder (services/signaux-service/app/ -> repo root)
ROOT = Path(os.environ.get("SIGNAUX_DIR") or Path(__file__).resolve().parents[3] / "signaux")
BROKERS = os.environ.get("KAFKA_BROKERS", "localhost:9092")
HIGH_CONF = float(os.environ.get("HIGH_CONF", "0.2664"))  # vision best_config.json conf_precision75
T_COMPLETED, T_SIGNALS = "jessour.analysis.completed", "jessour.signals.completed"
MAX_DETECTIONS = 300

data = Data.load(ROOT, HIGH_CONF)
log.info("loaded %d scored jessour from %s", len(data.points), ROOT)
state = {"kafka": False, "jobs_scored": 0}


async def kafka_worker(stop: asyncio.Event):
    from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

    while not stop.is_set():
        consumer = producer = None
        try:
            consumer = AIOKafkaConsumer(T_COMPLETED, bootstrap_servers=BROKERS, group_id="signaux-service",
                                        auto_offset_reset="earliest", enable_auto_commit=True)
            producer = AIOKafkaProducer(bootstrap_servers=BROKERS, compression_type="gzip", acks="all")
            await consumer.start()
            await producer.start()
            state["kafka"] = True
            log.info("kafka worker consuming %s", T_COMPLETED)
            async for msg in consumer:
                ev = json.loads(msg.value)
                if ev.get("status") != "done" or not ev.get("zone"):
                    continue  # failed job, or an old upload job without a zone: nothing to score
                dets = [d for d in ev.get("detections", []) if "lat" in d and "lon" in d][:MAX_DETECTIONS]
                budget = ev.get("budgetTnd")
                out = dike_signals(data, dets, float(budget) if budget else None)
                out.update(jobId=ev["jobId"], completedAt=datetime.now(timezone.utc).isoformat())
                await producer.send_and_wait(T_SIGNALS, json.dumps(out).encode(), key=ev["jobId"].encode())
                state["jobs_scored"] += 1
                log.info("job %s: %d dike(s) scored (%d matched)", ev["jobId"], out["summary"]["total"],
                         out["summary"]["matched"])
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


app = FastAPI(title="signaux-service", version="1.0", lifespan=lifespan)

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
    return {"service": "signaux-service", "status": "ok" if state["kafka"] else "degraded", "kafka": state["kafka"],
            "jessour": len(data.points), "bbox": data.bbox, "jobs_scored": state["jobs_scored"]}


@app.get("/zone")
def zone(lat: float = Query(..., ge=-90, le=90), lon: float = Query(..., ge=-180, le=180),
         budget: float | None = Query(None, gt=0, le=100_000_000, description="dinars tunisiens")):
    return zone_signals(data, lat, lon, budget)


@app.post("/dikes")
def dikes(detections: list[dict] = Body(..., embed=True), budget: float | None = Body(None, embed=True, gt=0)):
    if len(detections) > MAX_DETECTIONS:
        raise HTTPException(413, f"at most {MAX_DETECTIONS} detections")
    for d in detections:
        if not all(k in d for k in ("lat", "lon", "confidence")):
            raise HTTPException(400, "each detection needs lat, lon, confidence")
    return dike_signals(data, detections, budget)


@app.get("/trust")
def trust():
    return list(data.trust.values())
