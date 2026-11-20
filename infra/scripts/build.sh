#!/usr/bin/env bash
# Build every image of the stack, one heavy job at a time (laptop RAM rules).
# Host builds use the npm / uv caches, so images never download packages.
#
#   bash infra/scripts/build.sh                 # everything
#   bash infra/scripts/build.sh api-gateway     # one service (or: frontend, vision-service, signaux-service, auth-service, node-runtime)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export COMPOSE_PARALLEL_LIMIT=1 DOCKER_BUILDKIT=1
MIN_FREE_MB=${MIN_FREE_MB:-4000}

need_ram() {
  local free; free=$(free -m | awk 'NR==2{print $7}')
  if [ "$free" -lt "$MIN_FREE_MB" ]; then
    echo "!! only ${free} MiB RAM available (< ${MIN_FREE_MB}): close some browser tabs, then rerun." >&2
    ps -eo rss,comm --sort=-rss | awk 'NR>1{a[$2]+=$1} END{for(k in a) printf "   %6d MiB %s\n", a[k]/1024, k}' | sort -rn | head -5 >&2
    exit 1
  fi
}

node_runtime() {
  docker image inspect memoire/node-runtime:24 >/dev/null 2>&1 && return
  echo "== node runtime image"
  docker build -q -f "$ROOT/infra/docker/node-runtime.Dockerfile" -t memoire/node-runtime:24 "$ROOT/infra/docker"
}

nest() {
  local s=$1 d="$ROOT/services/$1"
  echo "== $s: install + compile (host)"
  need_ram
  (cd "$d" && npm install --prefer-offline --no-audit --no-fund --loglevel=error && npm run build --silent \
     && npm prune --omit=dev --no-audit --no-fund --loglevel=error)
  echo "== $s: image"
  docker build -q -t "memoire/$s:latest" "$d"
}

vision() {
  local d="$ROOT/services/vision-service"
  echo "== vision-service: python deps for linux/cp311 (uv cache)"
  [ -d "$d/.deps/fastapi" ] || uv pip install --target "$d/.deps" --python-version 3.11 \
      --python-platform x86_64-manylinux_2_28 -r "$d/requirements.txt"
  [ -f "$d/static/art/ndvi_2026.png" ] || "$ROOT/.venv/bin/python" "$d/tools/make_art.py"
  [ -f "$d/model/best_672.onnx" ] || "$ROOT/.venv/bin/python" "$d/tools/export_onnx.py"
  echo "== vision-service: image"
  docker build -q -t memoire/vision-service:latest "$d"
}

signaux() {
  local d="$ROOT/services/signaux-service"
  echo "== signaux-service: python deps for linux/cp311 (uv cache)"
  [ -d "$d/.deps/fastapi" ] || uv pip install --target "$d/.deps" --python-version 3.11 \
      --python-platform x86_64-manylinux_2_28 -r "$d/requirements.txt"
  echo "== signaux-service: image"
  docker build -q -t memoire/signaux-service:latest "$d"
}

frontend() {
  local d="$ROOT/frontend"
  echo "== frontend: install + next build (host)"
  need_ram
  # next build stops once to show its security-advisory reminder, then continues on the next run
  (cd "$d" && npm install --prefer-offline --no-audit --no-fund --loglevel=error \
     && (NEXT_TELEMETRY_DISABLED=1 npm run build || NEXT_TELEMETRY_DISABLED=1 npm run build))
  echo "== frontend: image"
  docker build -q -t memoire/frontend:latest "$d"
}

target=${1:-all}
node_runtime
case "$target" in
  node-runtime) ;;
  vision-service) vision ;;
  signaux-service) signaux ;;
  frontend) frontend ;;
  api-gateway|jessour-service|reports-service|auth-service) nest "$target" ;;
  all)
    for s in auth-service jessour-service reports-service api-gateway; do nest "$s"; done
    vision
    signaux
    frontend ;;
  *) echo "unknown target $target"; exit 1 ;;
esac
echo "done: $target"
