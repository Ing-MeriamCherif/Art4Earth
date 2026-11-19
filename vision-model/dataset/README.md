# Dataset: Mémoire de l'eau demo zone

Zone: Beni Khedache (Médenine), bbox WGS84 **10.14, 33.20, 10.25, 33.29** (~10 × 10 km).
Rasters are in **UTM 32N (EPSG:32632)** except CHIRPS (EPSG:4326).
Regenerate everything with `../.venv/bin/python scripts/download_data.py all` (downloaded 2026-11-18).

| Folder | Content | Resolution | Source | Licence / attribution |
|---|---|---|---|---|
| `sentinel2/2018_spring/` | Cloud-masked median (Mar–mid-May 2018) of B02, B03, B04, B08 as surface reflectance (0–1), `ndvi_median.tif`, `rgb_preview.tif`, `scenes.json` (dates used) | 10 m | Sentinel-2 L2A COGs via Element84 Earth Search (AWS) | Free. "Contains modified Copernicus Sentinel data 2018" |
| `sentinel2/2026_spring/` | Same for Mar–mid-May 2026 | 10 m | Same | "Contains modified Copernicus Sentinel data 2026" |
| `dem/copdem_glo30_utm.tif` | Elevation (m) | 30 m | Copernicus DEM GLO-30 (AWS open data) | Free. "Produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA" |
| `dem/slope_deg.tif` | Slope (degrees), derived from the DEM | 30 m | Derived | Same |
| `chirps/chirps_YYYY_mm.tif` | Annual rainfall 2006–2025 (mm) | ~5 km | CHIRPS v3.0, Climate Hazards Center (UCSB) | Free. Cite CHIRPS v3 (Climate Hazards Center, UCSB) |
| `chirps/chirps_mean_20yrs_mm.tif` | Mean annual rainfall 2006–2025 (zone mean ≈ 173 mm) | ~5 km | Derived | Same |
| `osm/*.geojson` | roads, places, buildings, waterways, dams_reservoirs, landuse_farming, heritage | Vector | OpenStreetMap via Overpass API | ODbL. "© OpenStreetMap contributors" |

## Processing notes

- **Reflectance:** each band's own `scale` and `offset` from the STAC metadata is applied. 2026 products (baseline 05.x) have a −0.1 offset that 2018 products (baseline 02.07) don't, so values are comparable across years.
- **Cloud mask:** Sentinel-2 SCL classes 4, 5, 6, 7, 11 are kept. Dates with < 50 % clear pixels over the zone are dropped. The zone spans MGRS tiles 32SNB and 32SPB, which are mosaicked per date.
- **NDVI sanity check:** median 0.156 (2018) / 0.184 (2026), 99th percentile 0.26 / 0.42. That's typical of arid land with scattered olive terraces. Calibrate the condition thresholds on visually checked jessour.
- `rgb_preview.tif` is for visual inspection only (reflectance 0–0.3 stretched to 0–255).

## High-resolution imagery (`highres/`)

Esri World Imagery, zoom 18 (~0.5 m ground resolution), downloaded with `scripts/download_highres.py`.
**Non-commercial hackathon demo use only.** Attribution: "Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community".

- `tiles/rRRR_cCCC.jpg`: 640×640 tiles, 64 px overlap, for Roboflow labelling and YOLO inference.
- `tiles_index.geojson`: each tile's footprint plus `origin_x`, `origin_y`, `pixel_size` (EPSG:3857) to convert detections to coordinates, and a rough `cloud_fraction`. Part of the Esri mosaic is cloudy here, so skip tiles with high values when labelling.
- `overview.jpg`: the whole zone, downscaled 16×.
- `xyz_cache/`: raw web tiles. Safe to delete once the tiles are cut.

## Labels (`labeling/`, `yolo_jessour/`)

- Class `jessr` (0): one dike/wall segment with a visible wall or shadow that holds a cultivated terrace (jessr dike, tabia bank, or check dam across a wadi).
- Pre-labelled by Claude at ≥ 60 % confidence on 2026-11-18, then reviewed tile by tile the same day:
  - 15 wrong boxes removed (building shadows, road-cut slopes, a ruined enclosure, plain field).
  - 21 missed dikes added.
  - 19 "background" tiles that actually held terraces were excluded and replaced with 10 verified-empty hillside tiles.
  - Result: **159 boxes in 26 tiles + 17 background tiles**. Pre-review labels are in `labeling/labels_backup_before_review/`. A human pass in Roboflow is still worthwhile.
- `labeling/labels/*.txt`: YOLO labels per tile. `review.json`: boxes below 60 % (not used). `skipped.json`: tiles with visible but unboxed structures, excluded from training. `selection.json`: tile ranking.
- `yolo_jessour/` (+ `yolo_jessour.zip`): train 35 tiles / 117 boxes (14 background), val 8 tiles / 42 boxes (3 background), with `data.yaml`. Rebuild with `scripts/labeling/export_yolo.py`.
