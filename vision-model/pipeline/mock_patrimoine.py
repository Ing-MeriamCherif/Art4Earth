"""Mock layer: the other traditional water structures of the Beni Khedache zone (besides jessour).

THIS IS SIMULATED DATA for the demo map. No model detects these structures yet. Every feature
carries `mock: true` and a `basis` field that says what is real (position from OSM, real place
name) and what is simulated. Placement follows documented rules for the Dahar / Matmata hills:

  barrage   OSM waterway=dam lines (REAL positions; condition and volume simulated)
  seuil     gabion recharge sills (CRDA) along the OSM wadis, in flatter valley stretches (< 8 deg)
  majel     buried cistern fed by an impluvium, next to dwellings (sampled from OSM buildings)
  fesguia   larger open cistern near ksour and villages; mostly old, degraded or abandoned
  tabia     earth bank (50-150 m long, 1-2 m high) on the low, gentle piedmont (slope 1-5 deg),
            drawn across the slope
  puits     shallow well in a wadi bed, within 1.5 km of a settlement (+ toponym Bir El Hamlia)
  source    spring at the real toponym Ain El Hammam

Sources: Bonvallot (IRD) on the small hydraulics of the Médenine region (the March 1979 floods
destroyed 8,832 dikes and tabias in the Beni Khedache delegation); Kouakbi thesis on the Rebiaa
Zammour watershed (fesguia and majel cisterns); WOCAT records "Jessour" and "Tabia" (Tunisia).

    .venv/bin/python vision-model/pipeline/mock_patrimoine.py
Writes vision-model/outputs/patrimoine_mock.geojson (then run mock_patrimoine_tunisie.py).
"""
from __future__ import annotations

import json
import math
import random
import re
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import transform as warp

ROOT = Path(__file__).resolve().parents[2]
VM = ROOT / "vision-model"
OSM = VM / "dataset" / "osm"
DEM = VM / "dataset" / "dem"
OUTS = [VM / "outputs" / "patrimoine_mock.geojson"]  # merged into the national layer by mock_patrimoine_tunisie.py
BBOX = (10.14, 33.20, 10.25, 33.29)  # west, south, east, north (plan.md)
rng = random.Random(20261120)


def load(name: str) -> list[dict]:
    return json.loads((OSM / name).read_text())["features"]


def centroid(geom: dict) -> tuple[float, float]:
    t, c = geom["type"], geom["coordinates"]
    pts = c if t == "LineString" else c[0] if t == "Polygon" else [c]
    xs, ys = zip(*[(p[0], p[1]) for p in pts])
    return sum(xs) / len(xs), sum(ys) / len(ys)


def dist_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    dx = (a[0] - b[0]) * 111_320 * math.cos(math.radians(33.25))
    dy = (a[1] - b[1]) * 110_574
    return math.hypot(dx, dy)


def offset(p: tuple[float, float], metres: float, bearing_deg: float) -> tuple[float, float]:
    b = math.radians(bearing_deg)
    return (p[0] + metres * math.sin(b) / (111_320 * math.cos(math.radians(p[1]))),
            p[1] + metres * math.cos(b) / 110_574)


def inside(p: tuple[float, float]) -> bool:
    return BBOX[0] <= p[0] <= BBOX[2] and BBOX[1] <= p[1] <= BBOX[3]


def spread(points: list, min_m: float, key=lambda x: x) -> list:
    """Greedy thinning: keep points at least min_m apart."""
    kept: list = []
    for x in points:
        if all(dist_m(key(x), key(k)) >= min_m for k in kept):
            kept.append(x)
    return kept


def pick_condition(weights: tuple[float, float, float]) -> str:
    return rng.choices(["working", "degrading", "abandoned"], weights=weights)[0]


# ------------------------------------------------------------------ terrain
dem_ds = rasterio.open(DEM / "copdem_glo30_utm.tif")
slope_ds = rasterio.open(DEM / "slope_deg.tif")
dem_a, slope_a = dem_ds.read(1), slope_ds.read(1)


def sample(ds, arr, p: tuple[float, float]) -> float | None:
    xs, ys = warp("EPSG:4326", ds.crs, [p[0]], [p[1]])
    r, c = ds.index(xs[0], ys[0])
    if 0 <= r < arr.shape[0] and 0 <= c < arr.shape[1]:
        return float(arr[r, c])
    return None


def downslope_bearing(p: tuple[float, float]) -> float:
    """Bearing (deg from north) of steepest descent, from the DEM gradient."""
    xs, ys = warp("EPSG:4326", dem_ds.crs, [p[0]], [p[1]])
    r, c = dem_ds.index(xs[0], ys[0])
    r = min(max(r, 1), dem_a.shape[0] - 2)
    c = min(max(c, 1), dem_a.shape[1] - 2)
    dzdx = (dem_a[r, c + 1] - dem_a[r, c - 1]) / 60.0   # east
    dzdy = (dem_a[r - 1, c] - dem_a[r + 1, c]) / 60.0   # north (row index grows southward)
    return (math.degrees(math.atan2(-dzdx, -dzdy)) + 360) % 360


# ------------------------------------------------------------------ reference layers
places = [f for f in load("places.geojson") if f["properties"].get("name:fr") not in (None, "Ruines")]
heritage = load("heritage.geojson")
buildings = load("buildings.geojson")
waterways = load("waterways.geojson")
dams = load("dams_reservoirs.geojson")

AR_FR = {  # OSM heritage names that only exist in Arabic
    "قصر أولاد بوعبيد": "Ksar Ouled Bou Abid", "قصر المحاضة": "Ksar El Mhadha", "قصر أولاد ابراهيم": "Ksar Ouled Brahim",
    "قصر زمور": "Ksar Zammour", "بلد الزاوي": "Bled Ezzaoui",
}
named: list[tuple[str, tuple[float, float]]] = []
for f in places + heritage:
    n = f["properties"].get("name:fr") or f["properties"].get("name") or ""
    n = AR_FR.get(n, n)
    n = re.sub(r"\s+ruines(\s+\d+)?$", "", n, flags=re.I).strip()
    n = re.sub(r"\s+\d+$", "", n)
    n = re.sub(r"\s*-\s*run?ines$", "", n, flags=re.I)  # OSM typo "- runines"
    if len(n) >= 6 and not re.search(r"\s\w$", n) and not n.lower().startswith("ruines") and "huilerie" not in n.lower() and n.isascii():
        named.append((n, centroid(f["geometry"])))
settlements = [centroid(f["geometry"]) for f in places]
ruins = [centroid(f["geometry"]) for f in heritage if f["properties"].get("historic") in ("ruins", "archaeological_site")]
ksour = [(n, p) for n, p in named if n.lower().startswith("ksar")]


def near_name(p: tuple[float, float]) -> str:
    n, q = min(named, key=lambda x: dist_m(p, x[1]))
    d = dist_m(p, q)
    return f"près de {n}" if d < 1500 else f"à {d / 1000:.1f} km de {n}".replace(".", ",")


features: list[dict] = []


def add(kind: str, idx: int, geom: dict, p: tuple[float, float], name: str, condition: str,
        capacity: float | None, detail: str, era: str, basis: str) -> None:
    features.append({"type": "Feature", "geometry": geom, "properties": {
        "id": f"{kind[:2].upper()}{idx:03d}", "type": kind, "name": name, "condition": condition,
        "capacity_m3": None if capacity is None else round(capacity), "detail": detail, "era": era,
        "lat": round(p[1], 6), "lon": round(p[0], 6),
        "elevation_m": None if (z := sample(dem_ds, dem_a, p)) is None else round(z),
        "basis": basis, "mock": True,
    }})


# ------------------------------------------------------------------ barrages (real OSM positions)
dam_pts = []
for i, f in enumerate(dams, 1):
    coords = f["geometry"]["coordinates"]
    p = centroid(f["geometry"])
    if not inside(p):
        continue
    length = sum(dist_m(tuple(a), tuple(b)) for a, b in zip(coords, coords[1:]))
    height = 2.0 + min(length, 120) / 30            # small earth / masonry dams: 2-6 m
    cap = length * height * 25                        # rough reservoir volume behind the wall
    dam_pts.append(p)
    add("barrage", i, f["geometry"], p, f"Barrage {near_name(p)}", pick_condition((6, 3, 1)), cap,
        f"Digue de {length:.0f} m, hauteur estimée {height:.1f} m".replace(".", ","),
        "Ouvrage moderne (CRDA, années 1990–2010)",
        "Position : OpenStreetMap. État et volume indicatifs, non vérifiés sur le terrain.")

# ------------------------------------------------------------------ seuils de recharge on the wadis
cands = []
for f in waterways:
    coords = f["geometry"]["coordinates"]
    acc = 0.0
    for a, b in zip(coords, coords[1:]):
        acc += dist_m(tuple(a), tuple(b))
        if acc >= 700:
            acc = 0.0
            p = (b[0], b[1])
            s = sample(slope_ds, slope_a, p)
            if inside(p) and s is not None and s < 8 and all(dist_m(p, d) > 400 for d in dam_pts):
                cands.append(p)
rng.shuffle(cands)
for i, p in enumerate(spread(cands, 900)[:22], 1):
    add("seuil", i, {"type": "Point", "coordinates": list(p)}, p, f"Seuil de recharge {near_name(p)}",
        pick_condition((5, 4, 1)), rng.uniform(300, 1500),
        "Seuil en gabions qui ralentit la crue et recharge la nappe de l'oued",
        "Ouvrage CRDA (années 1990–2010)",
        "Localisation indicative : oued (OpenStreetMap), tronçon peu pentu (< 8°). Non vérifié sur le terrain.")

# ------------------------------------------------------------------ majels near dwellings
bpts = [centroid(f["geometry"]) for f in buildings]
rng.shuffle(bpts)
majels = []
for b in spread(bpts, 180):
    p = offset(b, rng.uniform(15, 40), rng.uniform(0, 360))
    if inside(p):
        majels.append(p)
for i, p in enumerate(majels[:130], 1):
    near_ruin = any(dist_m(p, r) < 300 for r in ruins)
    cond = pick_condition((2, 3, 5) if near_ruin else (6, 3, 1))
    imp = rng.uniform(200, 1500)
    add("majel", i, {"type": "Point", "coordinates": list(p)}, p, f"Majel {near_name(p)}", cond,
        rng.uniform(15, 60), f"Citerne enterrée, impluvium ~{imp:.0f} m²", "Traditionnel",
        "Localisation indicative : près de l'habitat (OpenStreetMap). Non vérifié sur le terrain.")

# ------------------------------------------------------------------ fesguias near ksour and villages
anchors = [p for _, p in ksour] + settlements
fes = []
for a in anchors:
    for _ in range(rng.choice((1, 1, 2))):
        p = offset(a, rng.uniform(40, 140), rng.uniform(0, 360))
        if inside(p):
            fes.append(p)
for i, p in enumerate(spread(fes, 120)[:24], 1):
    add("fesguia", i, {"type": "Point", "coordinates": list(p)}, p, f"Fesguia {near_name(p)}",
        pick_condition((2, 4, 4)), rng.uniform(50, 250), "Bassin maçonné à ciel ouvert ou voûté, usage collectif",
        "Traditionnel (lié aux ksour)",
        "Localisation indicative : abords d'un ksar ou village (OpenStreetMap). Non vérifié sur le terrain.")

# ------------------------------------------------------------------ tabias on the gentle low piedmont
z_cut = np.percentile(dem_a, 35)
rows, cols = np.where((dem_a <= z_cut) & (slope_a >= 1) & (slope_a <= 5))
order = list(range(len(rows)))
rng.shuffle(order)
tab = []
for k in order:
    x, y = dem_ds.xy(rows[k], cols[k])
    lon, lat = warp(dem_ds.crs, "EPSG:4326", [x], [y])
    p = (lon[0], lat[0])
    if inside(p):
        tab.append(p)
    if len(tab) > 4000:
        break
for i, p in enumerate(spread(tab, 450)[:36], 1):
    length = rng.uniform(50, 150)
    across = (downslope_bearing(p) + 90) % 360       # the bank runs across the slope
    a, b = offset(p, length / 2, across), offset(p, -length / 2, across)
    add("tabia", i, {"type": "LineString", "coordinates": [list(a), list(b)]}, p, f"Tabia {near_name(p)}",
        pick_condition((4, 3, 3)), length * rng.uniform(4, 8),
        f"Banquette de terre de {length:.0f} m, 1 à 2 m de haut", "Traditionnel",
        "Localisation indicative : piémont bas, pente 1–5° (MNT Copernicus). Non vérifié sur le terrain.")

# ------------------------------------------------------------------ wells in wadi beds near settlements
wcands = []
for f in waterways:
    for c in f["geometry"]["coordinates"][::3]:
        p = (c[0], c[1])
        if inside(p) and min(dist_m(p, s) for s in settlements) < 1500:
            wcands.append(p)
rng.shuffle(wcands)
wells = spread(wcands, 600)[:16]
hamlia = next((centroid(f["geometry"]) for f in places if f["properties"].get("name:fr") == "Bir El Hamlia"), None)
for i, p in enumerate(wells, 1):
    add("puits", i, {"type": "Point", "coordinates": list(p)}, p, f"Puits {near_name(p)}",
        pick_condition((5, 3, 2)), None, f"Puits de surface, profondeur ~{rng.uniform(6, 25):.0f} m",
        "Traditionnel", "Localisation indicative : lit d'oued près d'un village (OpenStreetMap). Non vérifié sur le terrain.")
if hamlia:
    add("puits", len(wells) + 1, {"type": "Point", "coordinates": list(hamlia)}, hamlia, "Bir El Hamlia",
        "working", None, "Puits qui a donné son nom au hameau", "Traditionnel",
        "Toponyme OpenStreetMap (« Bir » = puits). Position du hameau, état indicatif.")

# ------------------------------------------------------------------ spring (real toponym)
ain = next((centroid(f["geometry"]) for f in places if f["properties"].get("name:fr") == "Ain El Hammam"), None)
if ain:
    add("source", 1, {"type": "Point", "coordinates": list(ain)}, ain, "Aïn El Hammam", "degrading", None,
        "Source (aïn), débit faible et irrégulier", "Naturelle, aménagée",
        "Toponyme OpenStreetMap (« Aïn » = source). État indicatif.")

# ------------------------------------------------------------------ write
counts: dict[str, int] = {}
for f in features:
    counts[f["properties"]["type"]] = counts.get(f["properties"]["type"], 0) + 1
out = {"type": "FeatureCollection", "metadata": {
    "mock": True, "generated_by": "vision-model/pipeline/mock_patrimoine.py", "seed": 20261120, "counts": counts,
    "note": "Données simulées pour la démonstration, sauf les positions marquées réelles (OSM) dans `basis`.",
}, "features": features}
for path in OUTS:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False))
print(counts, "->", ", ".join(str(p.relative_to(ROOT)) for p in OUTS))
