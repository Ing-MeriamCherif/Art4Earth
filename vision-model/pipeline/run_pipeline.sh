#!/usr/bin/env bash
# Run stages 2.5 -> 5 and the card crops in order.
#   bash pipeline/run_pipeline.sh            # YOLO detections on all tiles (needs torch + ultralytics)
#   bash pipeline/run_pipeline.sh --labels   # hand labels instead of the model (no torch needed)
set -euo pipefail
cd "$(dirname "$0")/.."
PY=../.venv/bin/python   # venv lives at the repo root, one level above vision-model/
if [ "${1:-}" = "--labels" ]; then
  $PY pipeline/detect.py --labels
  SRC=outputs/labels_as_detections.geojson
else
  $PY pipeline/detect.py --all
  SRC=outputs/detections.geojson
fi
$PY pipeline/condition.py "$SRC"
$PY pipeline/context.py
$PY pipeline/score.py
$PY pipeline/crops.py
echo "Pipeline done: outputs/jessour_scored.geojson"
