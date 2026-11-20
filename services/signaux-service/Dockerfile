# signaux-service: FastAPI supervisor of the vision model. No geo stack, no download at build time:
# Python deps are pre-resolved for linux/cp311 into .deps/ by infra/scripts/build.sh.
# The signaux pipeline outputs are mounted read-only at /data/signaux (see infra/docker-compose.yml).
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/opt/deps SIGNAUX_DIR=/data/signaux
WORKDIR /app
COPY .deps /opt/deps
COPY app ./app
USER nobody
EXPOSE 8001
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=2).status == 200 else 1)"
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "1"]
