# vision-service: FastAPI + YOLOv8n (ONNX, OpenCV DNN). No PyTorch, no download at build time:
# Python deps are pre-resolved for linux/cp311 into .deps/ by infra/scripts/build.sh.
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/opt/deps \
    MODEL_PATH=/app/model/best.onnx MODEL_CONFIG=/app/model/best_config.json \
    ART_DIR=/app/static/art CROPS_DIR=/data/outputs/crops OMP_NUM_THREADS=2
WORKDIR /app
COPY .deps /opt/deps
COPY model ./model
COPY static ./static
COPY app ./app
USER nobody
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
