# Decisions and assumptions

One line per assumption or fallback taken while building the signals layer. Steps append here automatically.
- Points source = 'osm_proxy': YOLO detections not available yet (satellite module in development). Rerun step 0 when ../dataset/detections.geojson exists.
- OSM proxy = centroids of dams/weirs (waterway=dam|weir) and farmland/orchards in bbox + buffer. They stand in for jessour so the pipeline can be tested end to end; their numbers are not jessr results.
- DEM read from the Copernicus GLO-30 COG on AWS (local dataset/dem file missing or not covering bbox + 2 km buffer).
- Catchments: D8 areas outside [1000, 5000000] m² replaced by a 300 m buffer (catchment_method='buffer').
- CHIRPS from the SERVIR ClimateSERV API (CHIRPS v2.0 daily, 0.05°) because Earth Engine is not authenticated here; same pixels as UCSB-CHG/CHIRPS/DAILY.
- CHIRPS per catchment = area-weighted mean of the 0.05° cells it overlaps; a catchment inside one cell takes that cell's value (same as sampling the centroid).
- OSM context from dataset/osm files (bbox only): distances near the zone edge may be overestimated.
- Rain validation skipped: gauge file data/raw/pluviometrie.csv not found (agridata.tn returned HTTP 403 to scripted download). Place pluviometrie.csv in signals/data/raw/; raw CHIRPS used.
- Sentinel-2 from Element84 Earth Search (sentinel-2-l2a COGs, scale/offset applied so pre/post-2022 baselines match) because Earth Engine is not authenticated here.
- NDVI pixels with red or NIR reflectance <= 0, or |NDVI| > 1, are masked (dark/shadow pixels made negative by the post-2022 -0.1 offset).
- NDVI per jessr-year = max over clear spring images of the zone-mean NDVI; an image counts as clear for a zone if >= 50% of its pixels are unmasked.
- Risk model skipped: 44 red / 17 green labelled jessr (< 20 in a class); abandon_risk_pct = NaN.
- CMIP6 from NEX-GDDP-CMIP6 (same data as GEE NASA/GDDP-CMIP6) via NASA NCCS THREDDS point subsets (file names listed from AWS S3, latest version v2.0 > v1.1), nearest 0.25° cell to the zone centre (the zone is smaller than one cell).
- Jessr with unknown NDVI condition (too few clear images) get 'restore' if reliability ≥ 50 %, else 'alternative' (the spec rules do not cover them).
