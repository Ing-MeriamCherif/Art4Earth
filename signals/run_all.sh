#!/usr/bin/env bash
# Run the signals layer end to end. Stops at the first error.
# Usage: ./run_all.sh            (uses .venv/bin/python if present)
#        PY=python ./run_all.sh
set -euo pipefail
cd "$(dirname "$0")"
PY="${PY:-$( [ -x .venv/bin/python ] && echo .venv/bin/python || echo python3 )}"
run() { echo; echo "=================== $*"; "$PY" "$@"; }

run src/00_points.py
run src/01_catchments.py
run src/02_extract_gee.py chirps
run src/02_extract_gee.py osm
run src/03_validate_rain.py
run src/04_water_model.py
run src/02_extract_gee.py s2
run src/05_trends.py
run src/06_ndvi.py
run src/07_risk_model.py
run src/02_extract_gee.py cmip6
run src/08_climate_2050.py
run src/13_ndvi_ml.py
run src/09_decision_export.py
run src/12_yearly_outlook.py
run src/14_finance_layer.py
run src/11_gain.py
run src/11_validation.py
run src/10_acceptance.py
