# Decisions and assumptions

One line per assumption or fallback taken while building the signals layer. Steps append here automatically.
- Detections kept at confidence >= 0.08 (vision team production_conf; 5-fold CV: about 6 in 10 detections touch a real dike and 6 in 10 dikes are found). The 0.4 of the spec would keep only 21 of 2,896 detections.
- DEM read from the Copernicus GLO-30 COG on AWS (local dataset/dem file missing or not covering bbox + 2 km buffer).
- Catchments: D8 areas outside [1000, 5000000] m² replaced by a 300 m buffer (catchment_method='buffer').
- CHIRPS from the SERVIR ClimateSERV API (CHIRPS v2.0 daily, 0.05°) because Earth Engine is not authenticated here; same pixels as UCSB-CHG/CHIRPS/DAILY.
- CHIRPS per catchment = area-weighted mean of the 0.05° cells it overlaps; a catchment inside one cell takes that cell's value (same as sampling the centroid).
- Daily rain stored once per distinct rain series (rain_daily.csv: series_id,date,rain_mm) with rain_series_map.csv (jessr_id -> series_id); cell weights rounded to 1 %.
- Rain validation skipped: gauge file data/raw/pluviometrie.csv not found (agridata.tn returned HTTP 403 to scripted download). Place pluviometrie.csv in signals/data/raw/; raw CHIRPS used.
- Sentinel-2 from Element84 Earth Search (sentinel-2-l2a COGs, scale/offset applied so pre/post-2022 baselines match) because Earth Engine is not authenticated here.
- NDVI pixels with red or NIR reflectance <= 0, or |NDVI| > 1, are masked (dark/shadow pixels made negative by the post-2022 -0.1 offset).
- NDVI per jessr-year = max over clear spring images of the zone-mean NDVI; an image counts as clear for a zone if >= 50% of its pixels are unmasked.
- CMIP6 from NEX-GDDP-CMIP6 (same data as GEE NASA/GDDP-CMIP6) via NASA NCCS THREDDS point subsets (file names listed from AWS S3, latest version v2.0 > v1.1), nearest 0.25° cell to the zone centre (the zone is smaller than one cell).
- Jessr with unknown NDVI condition (too few clear images) get 'restore' if reliability ≥ 50 %, else 'alternative' (the spec rules do not cover them).
- Top 10 only from detections with confidence >= 0.27 (vision team threshold where about 3 detections in 4 are real dikes), so donors are not sent to a false jessr.
- Yearly outlook = expected odds for each year (delta method with the CMIP6 change interpolated linearly between window centres), not a prediction of that year's actual rain. Baseline rain 1991-2025 is taken as the 1995-2014 reference climate.
- 2050 delta: per-month median over models, rescaled so the annual change equals the median model's annual change (a plain month-by-month median gave -20.5 % instead of -11 % for SSP2-4.5, because it picks the driest model in each month).
