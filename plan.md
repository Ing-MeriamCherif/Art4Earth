# Mémoire de l'eau: pipeline plan

Hackathon Art4Earth 2026, 19–20 November 2026, Université de Tunis.
Main theme: **Patrimoine bâti & changement climatique**. Also covers: Savoir-faire traditionnels, Numérique & données culturelles, Paysages culturels, Tourisme durable.

## Objective

Improve water resource management in Tunisia by **recovering rainwater that is currently lost** through the **revival of ancestral water structures** (jessour, meskat, cisterns), using AI to **identify, assess and prioritise** which ones to restore first.

> *Mieux capter l'eau de pluie aujourd'hui perdue, en redonnant vie aux ouvrages hydrauliques ancestraux, grâce à une IA qui les localise, évalue leur état et indique lesquels restaurer en priorité.*

We don't restore the structures ourselves. We give CRDAs, NGOs, funders and farmers the map of where restoration pays off most.

## Demo zone

Beni Khedache area (Médenine), dense jessour: about 10 × 10 km.
Bounding box (WGS84): **west 10.14, south 33.20, east 10.25, north 33.29**.

## Overview

```
 [1] DATA           [2] DETECTION          [3] CONDITION       [4] CONTEXT        [5] SCORE          [6] APP
 High-res tiles ──► rasterio tiling     ─► Sentinel-2 NDVI ─► DEM + rainfall ─► Weighted score ──► Streamlit map
 Sentinel-2         → OpenCV CLAHE         working/degraded    + OSM             + water volume     + Top 10
 DEM, CHIRPS, OSM   → YOLOv8n fine-tuned                                                            + art tab
                    → GPS points                                                                    (OpenCV visuals)
                    (fallback: NDVI mask
                     → OpenCV morphology)
```

## Stage 1: Data collection

| Data | Source | Used for | Folder |
|---|---|---|---|
| High-resolution imagery (~0.5 m, zoom 18), cut into 640×640 tiles with 64 px overlap | Esri World Imagery (non-commercial hackathon demo use, chosen 2026-11-18) | YOLO detection | `dataset/highres/` (script: `scripts/download_highres.py`) |
| Sentinel-2 L2A (10 m), spring 2018 and spring 2026 medians | Element84 Earth Search (AWS, open) | NDVI, condition, trend | `dataset/sentinel2/` ✅ |
| Copernicus DEM GLO-30 + slope | AWS open data | Slope, catchment area | `dataset/dem/` ✅ |
| CHIRPS v3 annual rainfall 2006–2025 (zone mean ≈ 173 mm) | UCSB Climate Hazards Center | Water potential | `dataset/chirps/` ✅ |
| Roads, villages, buildings, waterways, dams, farmland, heritage | OpenStreetMap (Overpass API) | Downstream impact, access | `dataset/osm/` ✅ |

Status: everything except high-res imagery was downloaded on 2026-11-18 (38 MB).
Script: `scripts/download_data.py [sentinel2|dem|chirps|osm|all]`. Sources, licences and processing notes: `dataset/README.md`.

## Stage 2: Detection (YOLOv8)

1. **Tiling** ✅ done (`scripts/download_highres.py`): 1,260 tiles of 640×640 with 64 px overlap in `dataset/highres/tiles/`, built straight from the Esri web tiles (no giant mosaic, to save RAM). Each tile's georeference is in `dataset/highres/tiles_index.geojson`.
2. **Preprocessing** (OpenCV): CLAHE contrast enhancement. Test on 10 tiles first. If used, apply to all tiles for both training and inference.
3. **Labelling** ✅ done and reviewed (2026-11-18): **159 boxes in 26 tiles + 17 verified-empty background tiles**, pre-labelled by Claude at ≥ 60 % confidence. The review removed 15 wrong boxes (building shadows, road cuts), added 21 missed dikes and replaced background tiles that contained terraces. Exported to `dataset/yolo_jessour/` (+ `.zip`). Class `jessr` = one distinct dike/wall segment with a visible wall or shadow that holds a cultivated terrace (jessr dike, tabia bank or check dam across a wadi). Ordinary field paths and roads are not labelled. Tiles were ranked by tree crowns in valley bottoms (`scripts/labeling/valley_rank.py`). **The team should still review the boxes in Roboflow**: some dikes in labelled tiles are missing, and boxes on diagonal walls are loose. No public professionally-labelled jessour dataset was found (MIS Check-Dam dataset is offline; the jessour inventories from the wadi Jir / Hallouf studies are not published).
4. **Fine-tuning** (Kaggle GPU): `yolov8n.pt`, 50 epochs, imgsz 640. Compare with and without `freeze=10` and keep the best mAP. No QLoRA (the model is only ~3M parameters).
5. **Inference** (laptop CPU): run `best.pt` on all tiles, then merge duplicates from overlapping tiles.
6. **Georeferencing**: convert box pixel coordinates to lat/lon using each tile's transform.

Output: `detections.geojson` (`id, lat, lon, confidence`).

**Fallback (no YOLO):** NDVI mask (green pixels in valley bottoms on dry slopes), then OpenCV `morphologyEx` + `connectedComponentsWithStats`, which gives one point per structure.

## Stage 3: Condition (rules)

NDVI = (B8 − B4) / (B8 + B4), cloud-masked spring median. Taken in a ~30 m buffer around each jessr.

| Rule | Condition |
|---|---|
| NDVI recent high (e.g. > 0.25) | 🟢 Working |
| NDVI recent low, earlier high | 🟠 Degrading |
| NDVI low in both periods | 🔴 Abandoned |

Calibrate thresholds on 10–15 visually checked jessour. Always compare the same season.

## Stage 4: Context

| Indicator | Method |
|---|---|
| Catchment area | `pysheds` from DEM (fallback: fixed estimate) |
| Slope | DEM |
| Rainfall | CHIRPS mean annual value at point |
| Downstream impact | Distance to villages, farmland, dams (OSM) |
| Access | Distance to nearest road (OSM) |

## Stage 5: Score and water volume

All indicators normalised to 0–1:

```
priority = 0.35 × water_potential + 0.25 × condition_need + 0.20 × downstream_impact
         + 0.10 × heritage_value + 0.10 × access
```

`condition_need` is highest for 🟠 degrading structures (cheapest to save).

```
volume (m³/year) = catchment_area (m²) × rainfall (m) × runoff_coefficient (0.1–0.3, stated as an assumption)
```

Output: `jessour_scored.geojson`, the single file the app reads.

## Stage 6: Web app (Streamlit + Folium)

| Tab | Content |
|---|---|
| Carte | Color-coded dots 🟢🟠🔴. Card: score and why, NDVI then vs now, YOLO confidence, m³/year, image crop with box (OpenCV) |
| Top 10 | Ranked list + total recoverable m³/year |
| Mémoire (art) | Valley drying then reviving (OpenCV blends, NDVI color maps) |
| Circuit | Tourist route through the most remarkable working jessour |

## Timeline

| When | Goal | Deliverable |
|---|---|---|
| Wed 18 Nov | Accounts (GEE, Kaggle + phone verification, Roboflow), data download, check rules | Ready |
| Thu 12:00–17:00 | Tiling, start labelling | **CP1 17:00**: idea + first jessour on screen |
| Thu 17:00–00:00 | Labelling, first training, NDVI, app skeleton | First model + empty map |
| Fri 00:00–03:00 | Inference, georeferencing, condition, context | **CP2**: real dots on the map |
| Fri 03:00–06:00 | Score, volume, Top 10, app | **CP3 06:00**: working MVP |
| Fri 06:00–12:00 | Art tab, tour, pitch deck, rehearsal | Pitch ready |
| Fri 13:00 | Pitch | |

## Roles

| Role | Tasks |
|---|---|
| AI / CV | Tiling, CLAHE, YOLO training, inference, georeferencing |
| Geo-data | Sentinel-2, NDVI, DEM, CHIRPS, OSM, score |
| Dev | Streamlit app, map, cards, Top 10 |
| Design / Art | Art tab, visuals, tour, slides |
| Pitch / Business | Research, BMC, figures, script, Q&A |

Everyone labels for 1–2 h on Thursday afternoon.

## Fallbacks

| Problem | Fallback |
|---|---|
| YOLO performs poorly | NDVI + OpenCV detection, YOLO shown as "v1 in training" |
| GEE not approved | Earth Search / Copernicus Browser (already used by the download script) |
| `pysheds` too slow | Fixed catchment estimate |
| App breaks last minute | Screenshots + recorded demo video |

## Laptop rules

Train only on Kaggle. Locally, run inference or Streamlit, one at a time. Close unused Brave tabs when processing GeoTIFFs.
