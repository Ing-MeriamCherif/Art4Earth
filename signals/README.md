# Signals layer: Mémoire de l'eau

For each jessr: water (P50 / P80 runoff, reliability), rainfall trend, vegetation condition,
abandonment risk, 2050 outlook and a recommended action. Final file:
`outputs/jessour_scored.geojson` (EPSG:4326, one Point per jessr; the app reads it).

```bash
cd signals
uv venv -p 3.11 .venv && uv pip install -p .venv/bin/python -r requirements.txt
./run_all.sh                 # every step in order, stops on error, ends with PASS/FAIL checks
.venv/bin/pytest -q tests    # unit tests on synthetic data (no network)
```

## Jessr points: temporary source

YOLO detections are still being produced by the satellite module. Until then step 0 uses an
**OSM proxy**: dams/weirs (`waterway=dam|weir`) and farmland/orchards in the zone
(`points.source: auto` → `osm_proxy`). When `../dataset/detections.geojson` (or a folder of YOLO
prediction `.txt` files set in `points.yolo_detections`) exists, `auto` switches to it.
`python src/00_points.py --source labels` uses the 159 hand-reviewed YOLO labels instead.
**Numbers computed on proxy points are for testing the pipeline only.**

## Data backends

`backend: auto` uses Google Earth Engine when `ee.Initialize(project=$EE_PROJECT)` works, else open data:

| Data | GEE | Open-data fallback |
|---|---|---|
| Daily rain | `UCSB-CHG/CHIRPS/DAILY` | SERVIR ClimateSERV API (CHIRPS v2.0 daily), per 0.05° cell |
| NDVI | `COPERNICUS/S2_SR_HARMONIZED` | Element84 Earth Search STAC (S2 L2A COGs) |
| Future climate | `NASA/GDDP-CMIP6` | NEX-GDDP-CMIP6 via NASA NCCS THREDDS point subsets |
| DEM | – | Copernicus GLO-30 COG on AWS |
| Villages, roads | – | Overpass API, else `../dataset/osm/` |

Rain gauges (agridata.tn) can't be downloaded by script (HTTP 403): put `pluviometrie.csv` in
`data/raw/` and rerun `src/03_validate_rain.py`, then steps 4 onward.

Every assumption or fallback is logged in `DECISIONS.md`. QC per step: `outputs/qc/`.
