"""Download the open datasets for the Mémoire de l'eau demo zone into ./dataset.

Usage:  ../.venv/bin/python scripts/download_data.py [sentinel2|dem|chirps|osm|all]

Only the demo bounding box is read from remote Cloud-Optimized GeoTIFFs (HTTP range
requests), so downloads stay small and memory use stays low.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import rasterio
import requests
from rasterio.crs import CRS
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_bounds

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dataset"

# Demo zone: Beni Khedache (Médenine). WGS84 lon/lat.
BBOX = (10.14, 33.20, 10.25, 33.29)
UTM = CRS.from_epsg(32632)
UA = {"User-Agent": "memoire-de-leau-hackathon/0.1"}

GDAL_ENV = dict(
    GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
    CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
    GDAL_HTTP_MAX_RETRY="4",
    GDAL_HTTP_RETRY_DELAY="2",
    AWS_NO_SIGN_REQUEST="YES",
)


def utm_grid(res):
    w, s, e, n = transform_bounds("EPSG:4326", UTM, *BBOX)
    w, s, e, n = (np.floor(w / res) * res, np.floor(s / res) * res,
                  np.ceil(e / res) * res, np.ceil(n / res) * res)
    width, height = int((e - w) / res), int((n - s) / res)
    return from_origin(w, n, res, res), width, height


def read_to_grid(url, transform, width, height, crs=UTM, resampling=Resampling.nearest):
    with rasterio.open(url) as src:
        with WarpedVRT(src, crs=crs, transform=transform, width=width, height=height,
                       resampling=resampling, nodata=src.nodata) as vrt:
            return vrt.read(1), src.nodata


def write_tif(path, arr, transform, crs=UTM, nodata=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(arr)
    with rasterio.open(path, "w", driver="GTiff", height=arr.shape[-2], width=arr.shape[-1],
                       count=1 if arr.ndim == 2 else arr.shape[0], dtype=arr.dtype, crs=crs,
                       transform=transform, nodata=nodata, compress="deflate") as dst:
        if arr.ndim == 2:
            dst.write(arr, 1)
        else:
            dst.write(arr)
    print("  wrote", path.relative_to(ROOT))


# ---------------------------------------------------------------- Sentinel-2
# SCL classes kept as clear: 4 vegetation, 5 bare soil, 6 water, 7 unclassified, 11 snow
CLEAR_SCL = {4, 5, 6, 7, 11}
BANDS = {"blue": "B02", "green": "B03", "red": "B04", "nir": "B08"}
PERIODS = {"2018_spring": "2018-03-01/2018-05-15", "2026_spring": "2026-03-01/2026-05-15"}


def reflectance(item, key, transform, width, height):
    asset = item.assets[key]
    rb = (asset.extra_fields.get("raster:bands") or [{}])[0]
    scale, offset = rb.get("scale", 0.0001), rb.get("offset", 0.0)
    dn, nodata = read_to_grid(asset.href, transform, width, height)
    refl = dn.astype("float32") * scale + offset
    refl[dn == (nodata if nodata is not None else 0)] = np.nan
    return refl


def sentinel2():
    from pystac_client import Client

    client = Client.open("https://earth-search.aws.element84.com/v1")
    transform, width, height = utm_grid(10)
    for period, rng in PERIODS.items():
        print(f"Sentinel-2 {period}")
        items = list(client.search(collections=["sentinel-2-l2a"], bbox=BBOX, datetime=rng,
                                   query={"eo:cloud_cover": {"lt": 20}}).items())
        # Group the two MGRS tiles of the same date into one acquisition.
        by_date = {}
        for it in items:
            by_date.setdefault(it.datetime.date(), []).append(it)
        stacks = {b: [] for b in BANDS.values()}
        used = []
        for date, its in sorted(by_date.items()):
            mosaic = {b: np.full((height, width), np.nan, "float32") for b in BANDS.values()}
            for it in its:
                scl, _ = read_to_grid(it.assets["scl"].href, transform, width, height)
                clear = np.isin(scl, list(CLEAR_SCL))
                for key, b in BANDS.items():
                    r = reflectance(it, key, transform, width, height)
                    r[~clear] = np.nan
                    fill = np.isnan(mosaic[b]) & ~np.isnan(r)
                    mosaic[b][fill] = r[fill]
            valid = np.mean(~np.isnan(mosaic["B04"]))
            print(f"  {date}: {len(its)} tile(s), {valid:.0%} clear pixels")
            if valid < 0.5:
                continue
            used.append(str(date))
            for b in BANDS.values():
                stacks[b].append(mosaic[b])
        if not used:
            print("  no usable scene")
            continue
        med = {b: np.nanmedian(np.stack(v), axis=0).astype("float32") for b, v in stacks.items()}
        d = OUT / "sentinel2" / period
        for b, arr in med.items():
            write_tif(d / f"{b}_median.tif", arr, transform, nodata=np.nan)
        ndvi = (med["B08"] - med["B04"]) / (med["B08"] + med["B04"] + 1e-6)
        write_tif(d / "ndvi_median.tif", ndvi.astype("float32"), transform, nodata=np.nan)
        rgb = np.stack([med["B04"], med["B03"], med["B02"]])
        rgb8 = np.clip(rgb / 0.3 * 255, 0, 255)
        write_tif(d / "rgb_preview.tif", np.nan_to_num(rgb8).astype("uint8"), transform)
        (d / "scenes.json").write_text(json.dumps({"dates": used, "range": rng}, indent=2))


# ---------------------------------------------------------------- DEM
def dem():
    print("Copernicus DEM GLO-30")
    url = ("https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N33_00_E010_00_DEM/"
           "Copernicus_DSM_COG_10_N33_00_E010_00_DEM.tif")
    transform, width, height = utm_grid(30)
    arr, _ = read_to_grid(url, transform, width, height, resampling=Resampling.bilinear)
    arr = arr.astype("float32")
    write_tif(OUT / "dem" / "copdem_glo30_utm.tif", arr, transform)
    gy, gx = np.gradient(arr, 30)
    slope = np.degrees(np.arctan(np.hypot(gx, gy))).astype("float32")
    write_tif(OUT / "dem" / "slope_deg.tif", slope, transform)


# ---------------------------------------------------------------- CHIRPS
def chirps(years=range(2006, 2026)):
    print("CHIRPS v3 annual rainfall")
    base = "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/annual/global/tifs/chirps-v3.0.{}.tif"
    pad = 0.1  # CHIRPS pixels are ~5 km, keep a margin
    w, s, e, n = BBOX[0] - pad, BBOX[1] - pad, BBOX[2] + pad, BBOX[3] + pad
    res = 0.05
    transform = from_origin(w, n, res, res)
    width, height = int(round((e - w) / res)), int(round((n - s) / res))
    stack = []
    for y in years:
        path = OUT / "chirps" / f"chirps_{y}_mm.tif"
        if path.exists():
            with rasterio.open(path) as src:
                stack.append(src.read(1))
            continue
        for attempt in range(5):
            try:
                with rasterio.Env(**GDAL_ENV, GDAL_HTTP_USERAGENT=UA["User-Agent"]):
                    arr, nodata = read_to_grid("/vsicurl/" + base.format(y), transform, width, height,
                                               crs=CRS.from_epsg(4326))
                break
            except Exception as ex:  # rate limited (429) or transient error
                print(f"  {y}: retry {attempt + 1} ({ex.__class__.__name__})")
                time.sleep(10 * (attempt + 1))
        else:
            print(f"  {y}: skipped")
            continue
        arr = arr.astype("float32")
        arr[arr < 0] = np.nan
        write_tif(path, arr, transform, crs=CRS.from_epsg(4326), nodata=np.nan)
        stack.append(arr)
        time.sleep(2)
    if stack:
        mean = np.nanmean(np.stack(stack), axis=0).astype("float32")
        write_tif(OUT / "chirps" / f"chirps_mean_{len(stack)}yrs_mm.tif", mean, transform,
                  crs=CRS.from_epsg(4326), nodata=np.nan)
        print(f"  zone mean annual rainfall: {np.nanmean(mean):.0f} mm ({len(stack)} years)")


# ---------------------------------------------------------------- OSM
OSM_LAYERS = {
    "roads": 'way["highway"]',
    "places": 'node["place"]',
    "buildings": 'way["building"]',
    "waterways": 'way["waterway"]',
    "dams_reservoirs": 'nwr["waterway"="dam"];nwr["man_made"="dam"];nwr["water"="reservoir"];nwr["landuse"="reservoir"]',
    "landuse_farming": 'way["landuse"~"farmland|orchard|meadow"]',
    "heritage": 'nwr["historic"];nwr["tourism"]',
}


def osm_to_geojson(data):
    feats = []
    for el in data["elements"]:
        tags = el.get("tags", {})
        if el["type"] == "node":
            geom = {"type": "Point", "coordinates": [el["lon"], el["lat"]]}
        elif "geometry" in el:
            coords = [[p["lon"], p["lat"]] for p in el["geometry"]]
            closed = len(coords) > 3 and coords[0] == coords[-1] and "highway" not in tags and "waterway" not in tags
            geom = {"type": "Polygon", "coordinates": [coords]} if closed else {"type": "LineString", "coordinates": coords}
        elif "center" in el:
            geom = {"type": "Point", "coordinates": [el["center"]["lon"], el["center"]["lat"]]}
        else:
            continue
        feats.append({"type": "Feature", "geometry": geom,
                      "properties": {"osm_id": f'{el["type"]}/{el["id"]}', **tags}})
    return {"type": "FeatureCollection", "features": feats}


def osm():
    print("OpenStreetMap (Overpass)")
    s, w, n, e = BBOX[1], BBOX[0], BBOX[3], BBOX[2]
    for name, sel in OSM_LAYERS.items():
        parts = "".join(f"{q}({s},{w},{n},{e});" for q in sel.split(";"))
        query = f"[out:json][timeout:90];({parts});out geom;"
        for attempt in range(4):
            r = requests.post("https://overpass-api.de/api/interpreter", data={"data": query},
                              headers=UA, timeout=120)
            if r.status_code == 200:
                break
            print(f"  {name}: HTTP {r.status_code}, retrying")
            time.sleep(15 * (attempt + 1))
        else:
            print(f"  {name}: failed")
            continue
        gj = osm_to_geojson(r.json())
        path = OUT / "osm" / f"{name}.geojson"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(gj))
        print(f"  wrote {path.relative_to(ROOT)} ({len(gj['features'])} features)")
        time.sleep(3)


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    jobs = {"sentinel2": sentinel2, "dem": dem, "chirps": chirps, "osm": osm}
    with rasterio.Env(**GDAL_ENV):
        for name, fn in jobs.items():
            if which in (name, "all"):
                fn()
