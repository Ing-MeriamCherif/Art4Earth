# Signals layer: Mémoire de l'eau

For each jessr: water (P50 / P80 runoff, reliability), rainfall trend, vegetation condition,
abandonment risk, outlook to 2030 and a recommended action. Final file:
`outputs/jessour_scored.geojson` (EPSG:4326, one Point per jessr; the app reads it).

```bash
cd signals
uv venv -p 3.11 .venv && uv pip install -p .venv/bin/python -r requirements.txt
./run_all.sh                 # every step in order, stops on error, ends with PASS/FAIL checks
.venv/bin/pytest -q tests    # unit tests on synthetic data (no network)
```

## Jessr points

Step 0 reads the YOLO detections in `../vision-model/outputs/detections.geojson` (`points.source: auto`),
kept at the vision team's production confidence (`production_conf` in `../vision-model/models/best_config.json`).
The Top 10 only takes detections at or above `conf_precision75` (about 3 in 4 are real dikes).
Fallbacks: `--source labels` (159 hand-reviewed labels) or `--source osm_proxy` (OSM dams/farmland).

## Extra steps

- `12_yearly_outlook.py`: expected odds for every year 2026-2030 (SSP2-4.5 and SSP5-8.5): CMIP6 change
  interpolated between 1995-2014 and 2021-2040, applied to the observed rain. No forecast beyond 2030 (config `horizon`).
  Out: `data/processed/outlook_yearly.csv`, `outputs/outlook_zone.csv`, `charts/outlook_zone.*`, `charts/hero_outlook.*`.
- `11_validation.py`: trust report, green/orange/red per check (backtest on unseen years, uncertainty,
  sensitivity to guessed parameters, climate-model checks, detection precision/recall, catchment overlap).
  Out: `outputs/qc/trust_report.csv`, `outputs/qc/11_validation.txt`.

Daily rain is stored once per distinct rain series (`rain_daily.csv`: series_id,date,rain_mm) with
`rain_series_map.csv` (jessr_id -> series_id): thousands of jessr share a few CHIRPS cells.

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
