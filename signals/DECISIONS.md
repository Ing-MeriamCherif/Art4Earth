# Decisions and assumptions

One line per assumption or fallback taken while building the signals layer. Steps append here automatically.
- Detections kept at confidence >= 0.08 (vision team production_conf; 5-fold CV: about 6 in 10 detections touch a real dike and 6 in 10 dikes are found). The 0.4 of the spec would keep only 21 of 2,896 detections.
- DEM read from the Copernicus GLO-30 COG on AWS (local dataset/dem file missing or not covering bbox + 2 km buffer).
- Water need per jessr = dike length × 50 m terrace depth × 300 mm crop deficit (olive/fig need not covered by rain on the terrace); sites without a length use 1000 m³.
- Catchments: D8 areas outside [1000, 5000000] m² replaced by a 300 m buffer (catchment_method='buffer').
- CHIRPS from the SERVIR ClimateSERV API (CHIRPS v2.0 daily, 0.05°) because Earth Engine is not authenticated here; same pixels as UCSB-CHG/CHIRPS/DAILY.
- CHIRPS per catchment = area-weighted mean of the 0.05° cells it overlaps; a catchment inside one cell takes that cell's value (same as sampling the centroid).
- Daily rain stored once per distinct rain series (rain_daily.csv: series_id,date,rain_mm) with rain_series_map.csv (jessr_id -> series_id); cell weights rounded to 1 %.
- Rain validation skipped: gauge file data/raw/pluviometrie.csv not found (agridata.tn returned HTTP 403 to scripted download). Place pluviometrie.csv in signals/data/raw/; raw CHIRPS used.
- Sentinel-2 from Element84 Earth Search (sentinel-2-l2a COGs, scale/offset applied so pre/post-2022 baselines match) because Earth Engine is not authenticated here.
- NDVI pixels with red or NIR reflectance <= 0, or |NDVI| > 1, are masked (dark/shadow pixels made negative by the post-2022 -0.1 offset).
- NDVI per jessr-year = max over clear spring images of the zone-mean NDVI; an image counts as clear for a zone if >= 50% of its pixels are unmasked.
- CMIP6 from NEX-GDDP-CMIP6 (same data as GEE NASA/GDDP-CMIP6) via NASA NCCS THREDDS point subsets (file names listed from AWS S3, latest version v2.0 > v1.1), nearest 0.25° cell to the zone centre (the zone is smaller than one cell).
- 2030 delta (near window 2021-2040): per-month median over models, rescaled so the annual change equals the median model's annual change (a plain month-by-month median picks the driest model in each month and overstates the change). No forecast beyond the horizon.
- ML vegetation forecast (step 13): gradient boosting on 2018-2026 NDVI contrast vs season rain, runoff and terrain; validated on 2024-2026 unseen years; driven by CMIP6-scaled rain. Forecast condition uses contrast only (the NDVI trend itself is not forecast).
- Jessr with unknown NDVI condition (too few clear images) get 'restore' if reliability ≥ 50 %, else 'alternative' (the spec rules do not cover them).
- ML vegetation forecast not used in decisions: its skill vs the naive forecast is -4.7% (it must beat 'each terrace keeps its average' to be used).
- Priority score 0-100 = weighted site factors (config `priority`: water 2030, condition, ML future degradation, downstream buildings within 1 km, road access, heritage within 500 m, detection confidence); 'alternative' sites ×0.3.
- Top 10 only from detections with confidence >= 0.27 (vision team threshold where about 3 detections in 4 are real dikes), so donors are not sent to a false jessr.
- Yearly outlook = expected odds for each year (delta method with the CMIP6 change interpolated linearly between window centres), not a prediction of that year's actual rain. Baseline rain 1991-2025 is taken as the 1995-2014 reference climate.
- Finance (step 14): unit costs, yields and prices in config `finance` are planning assumptions to replace with CRDA / Enda figures; gains follow the yearly water outlook (main scenario) to 2030, then the 2030 odds are held constant over the 20-year investment life (no forecast beyond 2030).
- Projected condition [2030] = today's NDVI contrast extended with each terrace's own 2018-2026 contrast trend (linear, 9 years of data): indicative only.
- Future signals per jessr for the map are in outputs/jessour_forecast.geojson (separate file so jessour_scored.geojson keeps exactly the contract columns).
- Finance cost Method A (WOCAT Jessour, IRA Médenine 2008, per ha of terrace): establishment 7,240 TD/ha and maintenance 2,153 TD/ha/yr today (labour at SMAG 21.336 TD/day, plants and material × 2.6); Method B only if CRDA unit prices are given.
- Gain (step 11_gain): terrace area = dike length × gain.terrace_depth_m (no observed terrace areas yet); water in = runoff + rain on the terrace; olive oil from water productivity; costs from cost_model.economics(); Monte Carlo on runoff, water productivity, oil yield and price.
