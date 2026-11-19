"""Step 2: extract rain, NDVI, future climate and OSM context per jessr.

Sub-commands:  chirps | s2 | cmip6 | osm | all

Backend: Google Earth Engine (project from $EE_PROJECT) when it initialises, otherwise
open-data fallbacks that give the same output tables:
  chirps  ClimateSERV API (CHIRPS v2.0 daily), one series per 0.05° CHIRPS cell, then an
          area-weighted mean over each catchment (a sub-pixel catchment = its pixel).
  s2      Element84 Earth Search STAC (Sentinel-2 L2A COGs), windowed reads.
  cmip6   NEX-GDDP-CMIP6 NetCDF files on AWS S3, read by HTTP range requests.
  osm     dataset/osm files + an Overpass query for a wider box (cached).
"""
from __future__ import annotations

import argparse
import functools
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import requests
from shapely.geometry import box

from common import (INTERIM, PROCESSED, RAW, bbox_buffered, decision, load_config, log,
                    metric_crs, qc_report, resolve, use_gee)

UA = {"User-Agent": "memoire-de-leau-hackathon/0.1"}


def catchments_ll(cfg) -> gpd.GeoDataFrame:
    return gpd.read_file(INTERIM / "catchments.geojson").to_crs("EPSG:4326")


def points(cfg) -> gpd.GeoDataFrame:
    return gpd.read_file(INTERIM / "jessour_points.geojson")


# ======================================================================== CHIRPS
def climateserv_job(base: str, params: dict, label: str) -> list[dict]:
    """Submit one ClimateSERV job, wait for it, return its data list (retries on failure)."""
    for attempt in range(5):
        try:
            job = requests.get(f"{base}/submitDataRequest/", params=params, headers=UA, timeout=120).json()
            if len(job) > 1:
                raise RuntimeError(job[1])
            for _ in range(600):
                prog = requests.get(f"{base}/getDataRequestProgress/", params={"id": job[0]},
                                    headers=UA, timeout=60).json()[0]
                if prog == -1:
                    raise RuntimeError("ClimateSERV job failed")
                if prog >= 100:
                    break
                time.sleep(3)
            return requests.get(f"{base}/getDataFromRequest/", params={"id": job[0]},
                                headers=UA, timeout=300).json()["data"]
        except Exception as exc:  # noqa: BLE001
            log.warning("ClimateSERV cell %s %s attempt %d: %s", label, params["begintime"], attempt + 1, exc)
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"ClimateSERV failed for cell {label} from {params['begintime']}")


def climateserv_series(cfg, lon: float, lat: float, start: str, end: str, cache_dir: Path) -> pd.Series:
    """Daily CHIRPS series for the 0.05° cell containing (lon, lat). Cached as CSV."""
    cs = cfg["chirps"]["cell_deg"]
    x0, y0 = np.floor(lon / cs) * cs, np.floor(lat / cs) * cs
    f = cache_dir / f"cell_{y0:.2f}_{x0:.2f}_{start}_{end}.csv"
    if f.exists():
        s = pd.read_csv(f, parse_dates=["date"]).set_index("date")["rain_mm"]
        return s
    m = cs * 0.3   # small polygon well inside the cell -> that cell's value
    poly = {"type": "Polygon", "coordinates": [[[x0 + m, y0 + m], [x0 + cs - m, y0 + m],
                                                 [x0 + cs - m, y0 + cs - m], [x0 + m, y0 + cs - m],
                                                 [x0 + m, y0 + m]]]}
    base = cfg["chirps"]["climateserv_url"]
    data = []
    # the API allows at most 20 years per request: ask in 10-year chunks
    for c0 in pd.date_range(start, end, freq=pd.DateOffset(years=10)):
        c1 = min(c0 + pd.DateOffset(years=10) - pd.Timedelta(days=1), pd.Timestamp(end))
        if c0 > c1:
            continue
        params = {"datatype": cfg["chirps"]["climateserv_datatype"], "begintime": c0.strftime("%m/%d/%Y"),
                  "endtime": c1.strftime("%m/%d/%Y"), "intervaltype": 0, "operationtype": 5,
                  "geometry": json.dumps(poly)}
        data += climateserv_job(base, params, f"{y0:.2f},{x0:.2f}")
    df = pd.DataFrame({"date": pd.to_datetime([d["date"] for d in data], format="%m/%d/%Y"),
                       "rain_mm": [d["value"]["avg"] for d in data]}).drop_duplicates("date").sort_values("date")
    df.loc[df["rain_mm"] < -900, "rain_mm"] = np.nan
    df.to_csv(f, index=False)
    return df.set_index("date")["rain_mm"]


def chirps_cell_weights(cfg, geoms: gpd.GeoDataFrame) -> dict[str, dict[tuple, float]]:
    """Area weights of each catchment over the 0.05° CHIRPS cells (metric areas)."""
    cs = cfg["chirps"]["cell_deg"]
    crs_m = metric_crs(cfg)
    out = {}
    for _, row in geoms.iterrows():
        g = row.geometry
        minx, miny, maxx, maxy = g.bounds
        cells = {}
        for x0 in np.arange(np.floor(minx / cs) * cs, maxx, cs):
            for y0 in np.arange(np.floor(miny / cs) * cs, maxy, cs):
                inter = g.intersection(box(x0, y0, x0 + cs, y0 + cs))
                if not inter.is_empty:
                    a = gpd.GeoSeries([inter], crs="EPSG:4326").to_crs(crs_m).area.iloc[0]
                    cells[(round(x0, 4), round(y0, 4))] = a
        if not cells:   # degenerate: sample the centroid cell
            c = g.centroid
            cells = {(round(np.floor(c.x / cs) * cs, 4), round(np.floor(c.y / cs) * cs, 4)): 1.0}
        tot = sum(cells.values())
        out[row["jessr_id"]] = {k: v / tot for k, v in cells.items()}
    return out


def chirps_open(cfg, geoms: gpd.GeoDataFrame) -> pd.DataFrame:
    decision("CHIRPS from the SERVIR ClimateSERV API (CHIRPS v2.0 daily, 0.05°) because Earth Engine "
             "is not authenticated here; same pixels as UCSB-CHG/CHIRPS/DAILY.")
    decision("CHIRPS per catchment = area-weighted mean of the 0.05° cells it overlaps; a catchment "
             "inside one cell takes that cell's value (same as sampling the centroid).")
    start, end = cfg["period"]["start"], cfg["period"]["end"]
    cache = RAW / "chirps_cells"
    cache.mkdir(exist_ok=True)
    weights = chirps_cell_weights(cfg, geoms)
    cells = sorted({c for w in weights.values() for c in w})
    cs = cfg["chirps"]["cell_deg"]
    log.info("CHIRPS: %d cells for %d catchments", len(cells), len(weights))
    with ThreadPoolExecutor(4) as ex:
        series = dict(zip(cells, ex.map(
            lambda c: climateserv_series(cfg, c[0] + cs / 2, c[1] + cs / 2, start, end, cache), cells)))
    frames = []
    for jid, w in weights.items():
        s = sum(series[c] * wt for c, wt in w.items())
        frames.append(pd.DataFrame({"jessr_id": jid, "date": s.index, "rain_mm": s.values}))
    return pd.concat(frames, ignore_index=True)


def chirps_gee(cfg, geoms: gpd.GeoDataFrame) -> pd.DataFrame:
    import ee
    fc_all = [ee.Feature(ee.Geometry(r.geometry.__geo_interface__), {"jessr_id": r.jessr_id})
              for r in geoms.itertuples()]
    cents = {r.jessr_id: ee.Geometry.Point([r.geometry.centroid.x, r.geometry.centroid.y])
             for r in geoms.itertuples()}
    ic = ee.ImageCollection("UCSB-CHG/CHIRPS/DAILY").select("precipitation")
    years = range(pd.Timestamp(cfg["period"]["start"]).year, pd.Timestamp(cfg["period"]["end"]).year + 1)
    rows = []
    for y in years:
        d0 = max(pd.Timestamp(f"{y}-01-01"), pd.Timestamp(cfg["period"]["start"]))
        d1 = min(pd.Timestamp(f"{y}-12-31"), pd.Timestamp(cfg["period"]["end"])) + pd.Timedelta(days=1)
        sub = ic.filterDate(str(d0.date()), str(d1.date()))
        dates = sub.aggregate_array("system:index").getInfo()
        img = sub.toBands()
        for i in range(0, len(fc_all), 200):
            fc = ee.FeatureCollection(fc_all[i:i + 200])
            res = img.reduceRegions(fc, ee.Reducer.mean(), scale=cfg["chirps"]["scale_m"]).getInfo()
            for ft in res["features"]:
                p = ft["properties"]
                jid = p["jessr_id"]
                vals = [p.get(f"{d}_precipitation") for d in dates]
                if any(v is None for v in vals):   # catchment smaller than a pixel: sample centroid
                    smp = img.reduceRegion(ee.Reducer.first(), cents[jid], cfg["chirps"]["scale_m"]).getInfo()
                    vals = [smp.get(f"{d}_precipitation") for d in dates]
                rows += [{"jessr_id": jid, "date": pd.to_datetime(d, format="%Y%m%d"), "rain_mm": v}
                         for d, v in zip(dates, vals)]
        log.info("CHIRPS GEE year %d done", y)
    return pd.DataFrame(rows)


def run_chirps(cfg):
    geoms = catchments_ll(cfg)
    df = chirps_gee(cfg, geoms) if use_gee(cfg) else chirps_open(cfg, geoms)
    df = df.sort_values(["jessr_id", "date"]).reset_index(drop=True)
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    df["rain_mm"] = df["rain_mm"].round(3)
    df.to_csv(PROCESSED / "rain_daily.csv", index=False)
    # QC
    full = pd.date_range(cfg["period"]["start"], cfg["period"]["end"], freq="D")
    per = df.groupby("jessr_id")["date"].nunique()
    d = pd.to_datetime(df["date"])
    qc_report("02_chirps", df, ["rain_mm"], [
        f"expected days per jessr: {len(full)}, min/max found: {per.min()} / {per.max()}",
        f"missing days (any jessr): {int((len(full) - per).clip(lower=0).sum())}",
        f"negative values: {int((df['rain_mm'] < 0).sum())}, NaN: {int(df['rain_mm'].isna().sum())}",
        f"complete hydrological years: {full[0].date()} .. {full[-1].date()} "
        f"({(full[-1].year - full[0].year)} years), data span {d.min().date()} .. {d.max().date()}",
        f"zone mean annual rain (mm): {df['rain_mm'].sum() / df['jessr_id'].nunique() / (len(full) / 365.25):.1f}",
    ])


# ======================================================================== Sentinel-2
def zone_masks(cfg, pts_m: gpd.GeoDataFrame, transform, shape):
    """Per jessr: boolean masks (terrace buffer, ring annulus) on the S2 grid."""
    from rasterio import features
    n = cfg["ndvi"]
    out = {}
    for r in pts_m.itertuples():
        terr = r.geometry.buffer(n["terrace_buffer_m"])
        ring = r.geometry.buffer(n["ring_outer_m"]).difference(r.geometry.buffer(n["ring_inner_m"]))
        out[r.jessr_id] = tuple(features.geometry_mask([g], shape, transform, invert=True,
                                                       all_touched=False) for g in (terr, ring))
    return out


def s2_open(cfg) -> pd.DataFrame:
    import rasterio
    from pystac_client import Client
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin
    from rasterio.vrt import WarpedVRT
    from rasterio.warp import transform_bounds
    from shapely.geometry import shape as shp

    decision("Sentinel-2 from Element84 Earth Search (sentinel-2-l2a COGs, scale/offset applied so "
             "pre/post-2022 baselines match) because Earth Engine is not authenticated here.")
    n = cfg["ndvi"]
    pts = points(cfg)
    pts_m = pts.to_crs(metric_crs(cfg))
    res = 10
    w, s, e, nn = pts_m.total_bounds
    pad = n["ring_outer_m"] + 50
    w, s, e, nn = (np.floor((w - pad) / res) * res, np.floor((s - pad) / res) * res,
                   np.ceil((e + pad) / res) * res, np.ceil((nn + pad) / res) * res)
    width, height = int((e - w) / res), int((nn - s) / res)
    transform = from_origin(w, nn, res, res)
    masks = zone_masks(cfg, pts_m, transform, (height, width))
    aoi_ll = box(*transform_bounds(metric_crs(cfg), "EPSG:4326", w, s, e, nn))
    remove = set(n["scl_remove"])

    def read(href, resampling):
        with rasterio.open(href) as src, WarpedVRT(src, crs=metric_crs(cfg), transform=transform,
                                                   width=width, height=height,
                                                   resampling=resampling) as vrt:
            return vrt.read(1)

    def scaled(item, key):
        a = item.assets[key]
        rb = (a.extra_fields.get("raster:bands") or [{}])[0]
        dn = read(a.href, Resampling.bilinear).astype("float32")
        refl = dn * rb.get("scale", 1e-4) + rb.get("offset", 0.0)
        refl[dn == 0] = np.nan
        return refl

    def process(item):
        try:
            scl = read(item.assets["scl"].href, Resampling.nearest)
            red, nir = scaled(item, "red"), scaled(item, "nir")
        except Exception as exc:  # noqa: BLE001
            log.warning("S2 %s read failed: %s", item.id, exc)
            return None
        with np.errstate(invalid="ignore", divide="ignore"):
            ndvi = (nir - red) / (nir + red)
        # non-positive reflectance (possible with the -0.1 offset of baseline >= 04.00) -> invalid
        ndvi[np.isin(scl, list(remove)) | ~(red > 0) | ~(nir > 0) | ~(np.abs(ndvi) <= 1)] = np.nan
        res_ = {}
        for jid, (mt, mr) in masks.items():
            vt, vr = ndvi[mt], ndvi[mr]
            ok = (np.isfinite(vt).mean() >= n["min_clear_fraction"] if vt.size else False)
            res_[jid] = (np.nanmean(vt) if ok else np.nan,
                         np.nanmean(vr) if np.isfinite(vr).mean() >= n["min_clear_fraction"] else np.nan)
        return item.datetime.date(), res_

    client = Client.open(n["stac_url"])
    rows = []
    for year in range(n["years"][0], n["years"][-1] + 1):
        cache = RAW / "s2_cache" / f"ndvi_{year}.csv"
        cache.parent.mkdir(exist_ok=True)
        if cache.exists():
            rows.append(pd.read_csv(cache))
            continue
        m0, m1 = min(n["months"]), max(n["months"])
        dt = f"{year}-{m0:02d}-01/{(pd.Timestamp(year=year, month=m1, day=1) + pd.offsets.MonthEnd(0)).date()}"
        items = list(client.search(collections=["sentinel-2-l2a"], intersects=aoi_ll.__geo_interface__,
                                   datetime=dt, query={"eo:cloud_cover": {"lt": n["max_scene_cloud"]}}).items())
        # one item per date: prefer the one whose footprint covers the whole AOI
        by_date = {}
        for it in items:
            d = it.datetime.date()
            cover = shp(it.geometry).contains(aoi_ll)
            if d not in by_date or (cover and not by_date[d][1]):
                by_date[d] = (it, cover)
        sel = [v[0] for v in by_date.values()]
        log.info("S2 %d: %d scenes (%d dates)", year, len(items), len(sel))
        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", AWS_NO_SIGN_REQUEST="YES",
                          GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2",
                          GDAL_HTTP_TIMEOUT="60", GDAL_HTTP_CONNECTTIMEOUT="20"):
            with ThreadPoolExecutor(4) as ex:
                results = [r for r in ex.map(process, sel) if r]
        recs = []
        for jid in masks:
            t = [r[1][jid][0] for r in results]
            g = [r[1][jid][1] for r in results]
            t_ok = [v for v in t if np.isfinite(v)]
            recs.append({"jessr_id": jid, "year": year, "n_images": len(t_ok),
                         "ndvi_terrace": max(t_ok) if t_ok else np.nan,
                         "ndvi_ring": np.nanmax(g) if np.isfinite(g).any() else np.nan})
        df = pd.DataFrame(recs)
        df.to_csv(cache, index=False)
        rows.append(df)
    return pd.concat(rows, ignore_index=True)


def s2_gee(cfg) -> pd.DataFrame:
    import ee
    n = cfg["ndvi"]
    pts_m = points(cfg).to_crs(metric_crs(cfg))
    terr, ring = [], []
    for r in pts_m.itertuples():
        t = gpd.GeoSeries([r.geometry.buffer(n["terrace_buffer_m"])], crs=pts_m.crs).to_crs(4326).iloc[0]
        g = gpd.GeoSeries([r.geometry.buffer(n["ring_outer_m"]).difference(
            r.geometry.buffer(n["ring_inner_m"]))], crs=pts_m.crs).to_crs(4326).iloc[0]
        terr.append(ee.Feature(ee.Geometry(t.__geo_interface__), {"jessr_id": r.jessr_id}))
        ring.append(ee.Feature(ee.Geometry(g.__geo_interface__), {"jessr_id": r.jessr_id}))
    remove = [c for c in n["scl_remove"]]
    aoi = ee.Geometry.Rectangle(list(bbox_buffered(cfg)))

    def ndvi(img):
        scl = img.select("SCL")
        bad = scl.remap(remove, [1] * len(remove), 0).eq(1)
        return img.normalizedDifference(["B8", "B4"]).rename("ndvi").updateMask(bad.Not())

    rows = []
    for year in range(n["years"][0], n["years"][-1] + 1):
        ic = (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterBounds(aoi)
              .filterDate(f"{year}-01-01", f"{year + 1}-01-01")
              .filter(ee.Filter.calendarRange(min(n["months"]), max(n["months"]), "month")).map(ndvi))
        img = ic.toBands()
        per = {}
        for name, fcs in (("terrace", terr), ("ring", ring)):
            for i in range(0, len(fcs), 200):
                res = img.reduceRegions(ee.FeatureCollection(fcs[i:i + 200]), ee.Reducer.mean(), 10).getInfo()
                for ft in res["features"]:
                    p = ft["properties"]
                    vals = [v for k, v in p.items() if k.endswith("_ndvi") and v is not None]
                    per.setdefault(p["jessr_id"], {})[name] = vals
        for jid, d in per.items():
            t = d.get("terrace", [])
            rows.append({"jessr_id": jid, "year": year, "n_images": len(t),
                         "ndvi_terrace": max(t) if t else np.nan,
                         "ndvi_ring": max(d.get("ring", [])) if d.get("ring") else np.nan})
    return pd.DataFrame(rows)


def run_s2(cfg):
    df = s2_gee(cfg) if use_gee(cfg) else s2_open(cfg)
    n = cfg["ndvi"]
    low = df["n_images"] < n["min_images"]
    df.loc[low, ["ndvi_terrace", "ndvi_ring"]] = np.nan
    df = df.sort_values(["jessr_id", "year"])[["jessr_id", "year", "ndvi_terrace", "ndvi_ring", "n_images"]]
    df[["ndvi_terrace", "ndvi_ring"]] = df[["ndvi_terrace", "ndvi_ring"]].round(4)
    df.to_csv(PROCESSED / "ndvi_yearly.csv", index=False)
    decision("NDVI pixels with red or NIR reflectance <= 0, or |NDVI| > 1, are masked (dark/shadow pixels "
             "made negative by the post-2022 -0.1 offset).")
    decision("NDVI per jessr-year = max over clear spring images of the zone-mean NDVI; an image counts "
             f"as clear for a zone if >= {n['min_clear_fraction']:.0%} of its pixels are unmasked.")
    qc_report("02_s2", df, ["year", "ndvi_terrace", "ndvi_ring", "n_images"],
              [f"jessr-years below min_images={n['min_images']} (set NaN): {int(low.sum())}",
               "clear images per year: " + str(df.groupby("year")["n_images"].median().to_dict())])


# ======================================================================== CMIP6
class HTTPRangeFile(io.RawIOBase):
    """Read-only file object over HTTP range requests, with a block cache (for h5py)."""

    def __init__(self, url: str, block: int = 1 << 20):
        self.url, self.block, self.pos, self.cache = url, block, 0, {}
        self.session = requests.Session()
        self.size = int(self.session.head(url, timeout=60).headers["Content-Length"])

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos

    def _block(self, i):
        if i not in self.cache:
            a = i * self.block
            b = min(a + self.block, self.size) - 1
            for attempt in range(5):
                try:
                    r = self.session.get(self.url, headers={"Range": f"bytes={a}-{b}"}, timeout=120)
                    r.raise_for_status()
                    self.cache[i] = r.content
                    break
                except Exception:  # noqa: BLE001
                    time.sleep(3 * (attempt + 1))
            else:
                raise IOError(f"range read failed {self.url}")
        return self.cache[i]

    def readinto(self, buf):
        n = min(len(buf), self.size - self.pos)
        if n <= 0:
            return 0
        out, p = bytearray(), self.pos
        while len(out) < n:
            i = p // self.block
            chunk = self._block(i)[p - i * self.block:]
            out += chunk[: n - len(out)]
            p += len(chunk)
        buf[:n] = out
        self.pos += n
        return n


def s3_get(url: str, params: dict) -> requests.Response:
    for attempt in range(5):
        try:
            r = requests.get(url, params=params, timeout=90)
            r.raise_for_status()
            return r
        except Exception as exc:  # noqa: BLE001
            log.warning("S3 listing attempt %d: %s", attempt + 1, str(exc)[:80])
            time.sleep(5 * (attempt + 1))
    raise IOError(f"S3 listing failed: {params}")


@functools.lru_cache(maxsize=None)
def nex_listing(s3_url: str, model: str, scenario: str) -> tuple[str, ...]:
    """All pr file keys for model/scenario (all members), from the S3 bucket listing."""
    import re
    prefix = f"NEX-GDDP-CMIP6/{model}/{scenario}/"
    r = s3_get(s3_url, {"list-type": 2, "prefix": prefix, "delimiter": "/"})
    keys = []
    for m in sorted(re.findall(r"<Prefix>[^<]*/([^/<]+)/</Prefix>", r.text)):
        token = None
        while True:
            params = {"list-type": 2, "prefix": f"{prefix}{m}/pr/"}
            if token:
                params["continuation-token"] = token
            r2 = s3_get(s3_url, params)
            keys += re.findall(r"<Key>([^<]+)</Key>", r2.text)
            nxt = re.findall(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", r2.text)
            if not nxt:
                break
            token = nxt[0]
    return tuple(keys)


def nex_key(cfg, model: str, scenario: str, year: int) -> str | None:
    """Latest version of the NEX-GDDP file for model/scenario/year (v2.0 > v1.1 > base)."""
    keys = [k for k in nex_listing(cfg["cmip6"]["s3_url"], model, scenario) if f"_{year}" in k.split("/")[-1]]
    for suffix in ("_v2.0.nc", "_v1.1.nc", f"_{year}.nc"):
        hit = sorted(k for k in keys if k.endswith(suffix))
        if hit:
            return hit[0]
    return None


def nex_point_year(cfg, key: str, lon: float, lat: float) -> pd.Series:
    """Daily pr (mm/day) at the nearest cell: NCCS THREDDS point subset (small CSV).

    The S3 files are chunked one global day per chunk, so reading a point from S3 means
    downloading the whole file; THREDDS subsets server side. S3 (h5py) is the last resort.
    """
    url = cfg["cmip6"]["thredds_url"] + "/" + key.replace("NEX-GDDP-CMIP6/", "")
    for attempt in range(4):
        try:
            r = requests.get(url, params={"var": "pr", "latitude": lat, "longitude": lon,
                                          "temporal": "all", "accept": "csv"}, headers=UA, timeout=180)
            r.raise_for_status()
            df = pd.read_csv(io.StringIO(r.text))
            tcol = df.columns[0]
            pcol = [c for c in df.columns if c.startswith("pr")][0]
            idx = pd.to_datetime(df[tcol].str[:10], errors="coerce")
            return pd.Series(df[pcol].to_numpy() * 86400.0, index=idx).dropna()
        except Exception as exc:  # noqa: BLE001
            log.warning("THREDDS %s attempt %d: %s", key.split("/")[-1], attempt + 1, str(exc)[:100])
            time.sleep(5 * (attempt + 1))
    return nex_point_year_s3(cfg, key, lon, lat)


def nex_point_year_s3(cfg, key: str, lon: float, lat: float) -> pd.Series:
    import h5py
    f = HTTPRangeFile(f"{cfg['cmip6']['s3_url']}/{key}")
    with h5py.File(f, "r") as h:
        lats, lons = h["lat"][:], h["lon"][:]
        i = int(np.argmin(np.abs(lats - lat)))
        j = int(np.argmin(np.abs(lons - (lon % 360))))
        pr = h["pr"][:, i, j].astype(float)
        t = h["time"]
        units = t.attrs["units"].decode() if isinstance(t.attrs["units"], bytes) else t.attrs["units"]
        cal = t.attrs.get("calendar", b"standard")
        cal = cal.decode() if isinstance(cal, bytes) else cal
        import cftime
        dates = cftime.num2date(t[:], units, calendar=cal)
    idx = pd.to_datetime([f"{d.year}-{d.month:02d}-{min(d.day, 28) if d.month == 2 else d.day:02d}"
                          for d in dates])
    return pd.Series(pr * 86400.0, index=idx)


def cmip6_open(cfg) -> pd.DataFrame:
    decision("CMIP6 from NEX-GDDP-CMIP6 (same data as GEE NASA/GDDP-CMIP6) via NASA NCCS THREDDS point "
             "subsets (file names listed from AWS S3, latest version v2.0 > v1.1), nearest 0.25° cell "
             "to the zone centre (the zone is smaller than one cell).")
    c = cfg["cmip6"]
    w, s, e, n = cfg["bbox"]
    lon, lat = (w + e) / 2, (s + n) / 2
    cache = RAW / "cmip6_cache"
    cache.mkdir(exist_ok=True)
    jobs = []
    for model in c["models"]:
        jobs += [(model, "historical", "hist", y) for y in range(c["hist"][0], c["hist"][1] + 1)]
        for sc in c["scenarios"]:
            jobs += [(model, sc, "future", y) for y in range(c["future"][0], c["future"][1] + 1)]

    def one(job):
        model, sc, per, y = job
        f = cache / f"{model}_{sc}_{y}.csv"
        if f.exists():
            return job, pd.read_csv(f, index_col=0, parse_dates=True).iloc[:, 0]
        if f.with_suffix(".missing").exists():
            return job, None
        key = nex_key(cfg, model, sc, y)
        if key is None:
            log.warning("no NEX file for %s %s %d", model, sc, y)
            f.with_suffix(".missing").touch()
            return job, None
        s_ = nex_point_year(cfg, key, lon, lat)
        s_.rename("pr_mm").to_csv(f)
        return job, s_

    rows = []
    with ThreadPoolExecutor(8) as ex:
        for (model, sc, per, y), s_ in ex.map(one, jobs):
            if s_ is None:
                continue
            m = s_.groupby(s_.index.month).sum()
            for scen in ([sc] if per == "future" else c["scenarios"]):
                rows += [{"model": model, "scenario": scen, "period": per, "year": y, "month": k,
                          "pr_mm": v} for k, v in m.items()]
    df = pd.DataFrame(rows)
    # drop model x scenario x period with fewer than half of the years (e.g. files missing on NEX)
    span = {"hist": c["hist"][1] - c["hist"][0] + 1, "future": c["future"][1] - c["future"][0] + 1}
    ny = df.groupby(["model", "scenario", "period"])["year"].nunique().reset_index(name="n_years")
    bad = ny[ny["n_years"] < 0.5 * ny["period"].map(span)]
    for r in bad.itertuples():
        decision(f"CMIP6 {r.model} {r.scenario} {r.period}: only {r.n_years} of {span[r.period]} years "
                 f"available on NEX-GDDP, model dropped for that scenario.")
        df = df[~((df["model"] == r.model) & (df["scenario"] == r.scenario))]
    return df.groupby(["model", "scenario", "period", "month"], as_index=False)["pr_mm"].mean()


def cmip6_gee(cfg) -> pd.DataFrame:
    import ee
    c = cfg["cmip6"]
    region = ee.Geometry.Rectangle(list(cfg["bbox"]))
    ic = ee.ImageCollection("NASA/GDDP-CMIP6").select("pr")
    rows = []
    for model in c["models"]:
        for sc in c["scenarios"]:
            for per, (y0, y1), scen in (("hist", c["hist"], "historical"), ("future", c["future"], sc)):
                sub = ic.filter(ee.Filter.eq("model", model)).filter(ee.Filter.eq("scenario", scen)) \
                    .filterDate(f"{y0}-01-01", f"{y1 + 1}-01-01")
                bands = [sub.filter(ee.Filter.calendarRange(m, m, "month")).sum()
                         .multiply(86400 / (y1 - y0 + 1)).rename(f"m{m:02d}") for m in range(1, 13)]
                img = ee.Image.cat(bands)
                vals = img.reduceRegion(ee.Reducer.mean(), region.centroid(), 27830).getInfo()
                rows += [{"model": model, "scenario": sc, "period": per, "month": m,
                          "pr_mm": vals.get(f"m{m:02d}")} for m in range(1, 13)]
    return pd.DataFrame(rows)


def run_cmip6(cfg):
    df = cmip6_gee(cfg) if use_gee(cfg) else cmip6_open(cfg)
    df["pr_mm"] = df["pr_mm"].round(3)
    df = df.sort_values(["model", "scenario", "period", "month"])
    df.to_csv(PROCESSED / "cmip6_monthly.csv", index=False)
    ann = df.groupby(["model", "scenario", "period"])["pr_mm"].sum().unstack("period")
    qc_report("02_cmip6", df, ["pr_mm"], [
        "models x scenarios found: " + str(df.groupby("scenario")["model"].nunique().to_dict()),
        "annual totals (mm):\n" + ann.round(1).to_string()])


# ======================================================================== OSM context
def overpass_context(cfg) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame] | None:
    cache = RAW / "osm_context.json"
    if not cache.exists():
        w, s, e, n = bbox_buffered(cfg)
        pad = 0.1   # ~10 km more so nearest features outside the zone are found
        bb = f"{s - pad},{w - pad},{n + pad},{e + pad}"
        q = (f'[out:json][timeout:120];(node["place"~"^(village|hamlet|town|city)$"]({bb});'
             f'way["highway"]({bb}););out geom;')
        try:
            r = requests.post("https://overpass-api.de/api/interpreter", data={"data": q}, headers=UA, timeout=180)
            r.raise_for_status()
            cache.write_text(r.text)
        except Exception as exc:  # noqa: BLE001
            log.warning("Overpass context failed: %s", exc)
            return None
    from shapely.geometry import LineString, Point
    els = json.loads(cache.read_text())["elements"]
    places = [Point(e_["lon"], e_["lat"]) for e_ in els if e_["type"] == "node"]
    roads = [LineString([(g["lon"], g["lat"]) for g in e_["geometry"]]) for e_ in els
             if e_["type"] == "way" and len(e_.get("geometry", [])) > 1]
    return (gpd.GeoDataFrame(geometry=places, crs=4326), gpd.GeoDataFrame(geometry=roads, crs=4326))


def run_osm(cfg):
    pts = points(cfg).to_crs(metric_crs(cfg))
    got = overpass_context(cfg)
    if got is None:
        decision("OSM context from dataset/osm files (bbox only): distances near the zone edge may be "
                 "overestimated.")
        d = resolve(cfg["points"]["osm_dir"])
        places = gpd.read_file(d / "places.geojson")
        places = places[places["place"].isin(["village", "hamlet", "town", "city"])]
        roads = gpd.read_file(d / "roads.geojson")
    else:
        places, roads = got
    places, roads = places.to_crs(pts.crs), roads.to_crs(pts.crs)
    pu, ru = places.geometry.union_all(), roads.geometry.union_all()
    out = pd.DataFrame({"jessr_id": pts["jessr_id"],
                        "dist_village_m": pts.geometry.distance(pu).round(0),
                        "dist_road_m": pts.geometry.distance(ru).round(0)})
    path = INTERIM / "context.csv"
    out.to_csv(path, index=False)
    qc_report("02_osm", out, ["dist_village_m", "dist_road_m"],
              [f"villages used: {len(places)}, road segments: {len(roads)}"])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", choices=["chirps", "s2", "cmip6", "osm", "all"])
    ap.add_argument("--config")
    args = ap.parse_args()
    cfg = load_config(args.config)
    todo = ["chirps", "s2", "cmip6", "osm"] if args.what == "all" else [args.what]
    for w in todo:
        {"chirps": run_chirps, "s2": run_s2, "cmip6": run_cmip6, "osm": run_osm}[w](cfg)


if __name__ == "__main__":
    main()
