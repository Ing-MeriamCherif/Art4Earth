"""Unit tests for the signals layer (synthetic data, no network). Run: .venv/bin/pytest -q"""
import json
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Point, box

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from common import hydro_year, load_config, load_module  # noqa: E402

CFG = load_config()
pts_mod = load_module("00_points")
cat_mod = load_module("01_catchments")
ex_mod = load_module("02_extract_gee")
val_mod = load_module("03_validate_rain")
wm = load_module("04_water_model")
tr_mod = load_module("05_trends")
nd_mod = load_module("06_ndvi")
cl_mod = load_module("08_climate_2050")
dx_mod = load_module("09_decision_export")


# ---------------------------------------------------------------- helpers
def synth_rain(jids=("J0001",), years=30, seed=0, wet_scale=6.0, p_wet=0.08):
    rng = np.random.default_rng(seed)
    dates = pd.date_range("1991-09-01", periods=None, end=f"{1991 + years}-08-31", freq="D")
    rows = []
    for j in jids:
        r = np.where(rng.random(len(dates)) < p_wet, rng.gamma(0.8, wet_scale, len(dates)), 0.0)
        rows.append(pd.DataFrame({"jessr_id": j, "date": dates.strftime("%Y-%m-%d"), "rain_mm": r}))
    return pd.concat(rows, ignore_index=True)


# ---------------------------------------------------------------- common
def test_hydro_year():
    d = pd.Series(["1991-08-31", "1991-09-01", "1992-08-31", "1992-09-01"])
    assert hydro_year(d, 9).tolist() == [1990, 1991, 1991, 1992]


def test_config_has_no_missing_sections():
    for k in ("bbox", "water", "points", "catchment", "ndvi", "cmip6", "risk", "seed"):
        assert k in CFG


# ---------------------------------------------------------------- step 0
def test_box_centre_to_lonlat_matches_tile_footprint():
    tiles = pts_mod.load_tiles(CFG)
    idx = json.load(open(Path(CFG["points"]["tiles_index"]).resolve() if Path(CFG["points"]["tiles_index"]).is_absolute()
                         else (Path(__file__).resolve().parent.parent / CFG["points"]["tiles_index"]).resolve()))
    ft = idx["features"][0]
    tid = Path(ft["properties"]["file"]).stem
    poly = gpd.GeoSeries.from_xy([0], [0])  # noqa: F841
    from shapely.geometry import shape
    fp = shape(ft["geometry"])
    df = pd.DataFrame({"tile_id": [tid, tid], "xc": [0.0, 0.5], "yc": [0.0, 0.5], "confidence": [1, 1]})
    g = pts_mod.boxes_to_points(df, tiles, 640)
    # top-left corner of the tile == footprint (min lon, max lat)
    assert g.geometry.x.iloc[0] == pytest.approx(fp.bounds[0], abs=1e-6)
    assert g.geometry.y.iloc[0] == pytest.approx(fp.bounds[3], abs=1e-6)
    # centre is inside the footprint
    assert fp.contains(g.geometry.iloc[1])


def test_dedupe_merges_close_points_keeps_most_confident():
    g = gpd.GeoDataFrame({"confidence": [0.5, 0.9, 0.7]},
                         geometry=[Point(500000, 3680000), Point(500010, 3680000), Point(500100, 3680000)],
                         crs=32632).to_crs(4326)
    out = pts_mod.dedupe(g, 15, "EPSG:32632")
    assert len(out) == 2
    assert sorted(out["confidence"].tolist()) == [0.7, 0.9]


def test_build_points_labels_source(monkeypatch):
    monkeypatch.setattr(pts_mod, "decision", lambda *a: None)
    cfg = json.loads(json.dumps(CFG))
    cfg["points"]["source"] = "labels"
    g = pts_mod.build_points(cfg)
    assert len(g) > 100 and g["jessr_id"].is_unique
    assert g["jessr_id"].str.match(r"^J\d{4}$").all()
    w, s, e, n = CFG["bbox"]
    assert g["lon"].between(w - 0.05, e + 0.05).all() and g["lat"].between(s - 0.05, n + 0.05).all()


# ---------------------------------------------------------------- step 1
def test_snap_picks_max_accumulation_within_radius():
    acc = np.zeros((11, 11))
    acc[5, 7] = 50      # within radius 2
    acc[0, 0] = 999     # outside the window
    assert cat_mod.snap(acc, 5, 5, 2) == (5, 7)


def test_d8_catchment_on_synthetic_valley(tmp_path):
    import rasterio
    from rasterio.transform import from_origin
    ny, nx = 60, 40
    yy, xx = np.mgrid[0:ny, 0:nx]
    dem = (np.abs(xx - nx // 2) * 2.0 + (ny - yy) * 0.5 + 100).astype("float32")  # V valley draining south
    p = tmp_path / "dem.tif"
    with rasterio.open(p, "w", driver="GTiff", height=ny, width=nx, count=1, dtype="float32",
                       crs="EPSG:32632", transform=from_origin(600000, 3680000, 30, 30), nodata=-9999) as d:
        d.write(dem, 1)
    grid, fdir, acc = cat_mod.hydro_grids(str(p))
    r, c = cat_mod.snap(acc, 50, nx // 2 + 1, 2)
    assert c == nx // 2           # snapped onto the valley axis
    mask = np.asarray(grid.catchment(x=c, y=r, fdir=fdir, dirmap=cat_mod.DIRMAP, xytype="index")).astype(bool)
    assert mask.sum() > 0.5 * r * nx   # most of the upstream area drains to this outlet


def test_slope_of_plane():
    dem = np.tile(np.arange(10) * 30.0, (10, 1))   # rises 30 m per 30 m cell -> 45°
    assert np.allclose(cat_mod.slope_deg(dem, 30), 45)


# ---------------------------------------------------------------- step 2
def test_chirps_cell_weights_sum_to_one_and_split():
    g = gpd.GeoDataFrame({"jessr_id": ["A", "B"]},
                         geometry=[box(10.14, 33.21, 10.16, 33.22), box(10.11, 33.21, 10.12, 33.22)], crs=4326)
    w = ex_mod.chirps_cell_weights(CFG, g)
    assert pytest.approx(sum(w["A"].values())) == 1 and len(w["A"]) == 2   # straddles 10.15
    assert len(w["B"]) == 1                                                  # inside one cell


def test_zone_masks_ring_excludes_terrace():
    from rasterio.transform import from_origin
    pts = gpd.GeoDataFrame({"jessr_id": ["J1"]}, geometry=[Point(600500, 3680500)], crs=32632)
    _, _, t, r = ex_mod.zone_masks(CFG, pts, from_origin(600000, 3681000, 10, 10), (100, 100))["J1"]
    assert t.sum() > 0 and r.sum() > t.sum() and not (t & r).any()


# ---------------------------------------------------------------- step 3
def test_gauge_cleaning_and_stats(tmp_path):
    d = pd.date_range("2000-01-01", "2000-03-31")
    vals = np.ones(len(d))
    vals[:10] = -999       # January loses 10 days -> > 20 % missing -> dropped
    csv = tmp_path / "g.csv"
    pd.DataFrame({"Station": "Médenine", "Date": d.strftime("%d/%m/%Y"), "Pluviometrie": vals,
                  "Latitude": 33.35, "Longitude": 10.5}).to_csv(csv, index=False)
    g = val_mod.load_gauges(csv)
    assert (g["rain_mm"] >= 0).all() and g["lat"].notna().all()
    m = val_mod.monthly_clean(g, 0.2)
    assert m["ym"].astype(str).tolist() == ["2000-02", "2000-03"]
    assert val_mod.norm("Médenine") == "medenine"
    s = val_mod.stats_pair(pd.Series([2.0, 4, 6]), pd.Series([1.0, 2, 3]))
    assert s["r"] == pytest.approx(1) and s["bias"] == pytest.approx(2)


# ---------------------------------------------------------------- step 4
def test_water_model_contract_and_invariants():
    rain = synth_rain(("J0001", "J0002"))
    cat = pd.DataFrame({"jessr_id": ["J0001", "J0002"], "catchment_area_m2": [50000, 500000]})
    out = wm.run(rain, cat, CFG, n_boot=200)
    assert list(out.columns) == wm.OUT_COLS
    assert (out["n_years"] == 30).all()
    assert (out["runoff_p80_m3"] <= out["runoff_p50_m3"]).all()
    assert out["reliability_pct"].between(0, 100).all()
    assert (out["runoff_p80_low_m3"] <= out["runoff_p80_high_m3"]).all()
    # bigger catchment, same rain -> more water and higher reliability
    a, b = out.set_index("jessr_id").loc["J0001"], out.set_index("jessr_id").loc["J0002"]
    assert b["runoff_p50_m3"] > a["runoff_p50_m3"] and b["reliability_pct"] >= a["reliability_pct"]
    assert abs(b["reliability_pct"] - b["reliability_empirical_pct"]) < 20


def test_water_model_volume_formula():
    dates = pd.date_range("2000-09-01", "2001-08-31")
    rain = pd.DataFrame({"jessr_id": "J1", "date": dates.strftime("%Y-%m-%d"), "rain_mm": 0.0})
    rain.loc[0, "rain_mm"] = 18.0       # 10 mm above an 8 mm threshold
    y = wm.yearly_runoff(rain, pd.Series({"J1": 10000.0}), 8.0, 0.2, 9)
    assert y["runoff_m3"].iloc[0] == pytest.approx(0.2 * 10 / 1000 * 10000)   # = 20 m³


def test_water_model_all_dry_gives_zero():
    rain = synth_rain(p_wet=0.0)
    out = wm.run(rain, pd.DataFrame({"jessr_id": ["J0001"], "catchment_area_m2": [1e5]}), CFG, n_boot=20)
    r = out.iloc[0]
    assert r["runoff_p50_m3"] == 0 and r["reliability_pct"] == 0 and r["dry_year_share"] == 1


def test_mixed_quantiles():
    assert wm.mixed_quantile(0.2, 0.3, 2.0, 100.0) == 0.0   # P80 below the dry mass
    assert wm.mixed_quantile(0.5, 0.0, 2.0, 100.0) > wm.mixed_quantile(0.2, 0.0, 2.0, 100.0)


# ---------------------------------------------------------------- step 5
def test_trend_recovers_known_slope():
    rng = np.random.default_rng(1)
    v = 150 + 2.0 * np.arange(34) + rng.normal(0, 5, 34)
    s, p = tr_mod.sen_mk(v)
    assert s == pytest.approx(2.0, abs=0.4) and p < 0.05


def test_yearly_indices_heavy_days():
    rain = synth_rain(years=2)
    rain.loc[5, "rain_mm"] = 25.0
    y = tr_mod.yearly_indices(rain, [10, 20], 9)
    assert len(y) == 2 and y["days_gt20"].iloc[0] >= 1 and (y["days_gt10"] >= y["days_gt20"]).all()


# ---------------------------------------------------------------- step 6
def test_fill_single_gaps_only():
    s = pd.Series([1.0, np.nan, 3.0, np.nan, np.nan, 6.0])
    out = nd_mod.fill_single_gaps(s)
    assert out[1] == 2.0 and np.isnan(out[3]) and np.isnan(out[4])


def test_condition_rules():
    c = CFG["ndvi"]["condition"]
    assert nd_mod.classify(0.08, 0.0, c) == "green"
    assert nd_mod.classify(0.08, -0.02, c) == "orange"
    assert nd_mod.classify(0.03, 0.0, c) == "orange"
    assert nd_mod.classify(0.01, 0.0, c) == "red"


def test_ndvi_signals_early_warning():
    years = list(range(2018, 2027))
    terr = [0.40, 0.40, 0.39, 0.39, 0.38, 0.38, 0.37, 0.37, 0.37]
    ring = [0.20, 0.20, 0.20, 0.20, 0.20, 0.20, 0.20, 0.20, 0.20]
    nd = pd.DataFrame({"jessr_id": "J1", "year": years, "ndvi_terrace": terr, "ndvi_ring": ring, "n_images": 5})
    r = nd_mod.signals(nd, CFG).iloc[0]
    assert r["condition"] == "green" and r["early_warning"]
    nd2 = nd.assign(ndvi_terrace=np.nan)
    assert not nd_mod.signals(nd2, CFG).iloc[0]["ndvi_valid"]


# ---------------------------------------------------------------- step 8
def test_delta_method():
    rows = []
    for m in ("A", "B", "C"):
        for month in range(1, 13):
            rows += [{"model": m, "scenario": "ssp245", "period": "hist", "month": month, "pr_mm": 10.0},
                     {"model": m, "scenario": "ssp245", "period": "future", "month": month,
                      "pr_mm": {"A": 8.0, "B": 9.0, "C": 20.0}[m]}]
    d = cl_mod.deltas(pd.DataFrame(rows))
    assert np.allclose(d["delta"], 0.9)    # median of 0.8, 0.9, 2.0
    rain = synth_rain(years=1)
    r2 = cl_mod.apply_delta(rain, d.set_index("month")["delta"])
    assert r2["rain_mm"].sum() == pytest.approx(0.9 * rain["rain_mm"].sum())


# ---------------------------------------------------------------- step 9
@pytest.mark.parametrize("row,expected", [
    ({"early_warning": True, "condition": "green", "reliability_pct": 10}, "repair_now"),
    ({"early_warning": False, "condition": "green", "reliability_pct": 10}, "maintain"),
    ({"early_warning": False, "condition": "orange", "reliability_pct": 10, "reliability_2050_pct": 60}, "restore"),
    ({"early_warning": False, "condition": "orange", "reliability_pct": 90, "reliability_2050_pct": 40}, "alternative"),
    ({"early_warning": False, "condition": "red", "reliability_pct": 70}, "rebuild"),
    ({"early_warning": False, "condition": "red", "reliability_pct": 20}, "alternative"),
    ({"early_warning": False, "condition": None, "reliability_pct": 70}, "restore"),
])
def test_decision_rules(row, expected):
    row = pd.Series({"reliability_2050_pct": np.nan, **row})
    assert dx_mod.decide(row, 50)[0] == expected


def test_pitch_sentence():
    row = pd.Series({"runoff_p50_m3": 2400.4, "runoff_p80_m3": 1100, "years_out_of_10": 7,
                     "years_out_of_10_2050": 6, "recommended_action": "repair_now"})
    s = dx_mod.pitch(row)
    assert "about 2,400 m³" in s and "at least 1,100 m³" in s and "6 years out of 10" in s
    assert s.endswith("repair now.")


# ---------------------------------------------------------------- step 11
def test_trust_lights_and_coverage():
    va = load_module("11_validation")
    assert va.light(3, [5, 10]) == "GREEN" and va.light(7, [5, 10]) == "ORANGE" and va.light(12, [5, 10]) == "RED"
    assert va.light(0.9, [0.8, 0.6], True) == "GREEN" and va.light(0.5, [0.8, 0.6], True) == "RED"
    assert va.light(float("nan"), [1, 2]) == "N/A"
    t = pd.DataFrame({"runoff_m3": [10, 20, 30, 40], "runoff_p80_m3": [15, 15, 15, 15]})
    assert va.coverage(t, "runoff_p80_m3") == 75


# ---------------------------------------------------------------- series rain + step 12
def test_series_rain_equals_per_jessr():
    rain = synth_rain(("A",), years=20)
    cat = pd.DataFrame({"jessr_id": ["J1", "J2"], "catchment_area_m2": [20000, 80000]})
    per_j = pd.concat([rain.assign(jessr_id=j) for j in ("J1", "J2")])
    a = wm.run(per_j, cat, CFG, n_boot=0).set_index("jessr_id")
    smap = pd.DataFrame({"jessr_id": ["J1", "J2"], "series_id": ["S1", "S1"]})
    b = wm.run(rain.rename(columns={"jessr_id": "series_id"}).assign(series_id="S1"), cat, CFG, 0, smap)
    b = b.set_index("jessr_id")
    for c in ("runoff_p50_m3", "runoff_p80_m3", "reliability_pct", "reliability_empirical_pct"):
        assert np.allclose(a[c], b[c])
    # volumes scale with area
    assert b.loc["J2", "runoff_p50_m3"] == pytest.approx(4 * b.loc["J1", "runoff_p50_m3"])


def test_outlook_year_factor_interpolation():
    ol = load_module("12_yearly_outlook")
    cen = {"hist": 2004.5, "near": 2030.5, "future": 2050.5}
    r = {"near": np.full(12, 0.9), "future": np.full(12, 0.8)}
    assert np.allclose(ol.year_factor(2004.5, r, cen), 1.0)
    assert np.allclose(ol.year_factor(2030.5, r, cen), 0.9)
    assert np.allclose(ol.year_factor(2040.5, r, cen), 0.85)
    assert np.allclose(ol.year_factor(2050.5, r, cen), 0.8)
    assert 0.9 < ol.year_factor(2027, r, cen)[0] < 1.0
