"""National water-heritage layer for the map, calibrated on Tunisia's official figures.

What is real, what is estimated (each feature says it in `basis`):

  Large dams     REAL list and positions: 34 of the 37 large dams (Rapport national du secteur de l'eau 2022:
                 37 large dams, 2 313 Mm3), coordinates from fr.wikipedia "Barrages de Tunisie" or the named
                 OSM dam; capacity = ONAGRI estimate of 10/10/2025; Mellègue silting from La Presse (06/2026).
  Hill dams      236 (official count, 294 Mm3 in total): REAL OSM dam positions (named ones keep their
                 name), spaced >= 400 m; capacities scaled so the total is 294 Mm3.
  Hill lakes     925 (official count, 96 Mm3 initial, ~48 Mm3 today after silting): REAL OSM reservoir and
                 dam positions; per-lake silting drawn so the national total matches ~50 %.
  Oases          210 (Ministère de l'Environnement: 210 oases, 40 803 ha), split by governorate as the
                 published area shares (Kébili 49 %, Tozeur 24 %, Gabès 21 %, Gafsa 6 %), around real towns.
  Jessour        valley systems of the Dahar / Matmata hills (Médenine, Tataouine, Gabès): talweg cells of the
                 Copernicus 90 m DEM between 250 and 700 m (WOCAT: 400-600 m, 100-150 mm of rain).
  Tabias         piedmont (slope 1-5 deg, 60-400 m) of the south and the centre.
  Meskat         Sahel (Sousse, Monastir, Mahdia), gentle slopes 1-6 deg.
  Majels         near real villages of the south, the centre and Sfax; fesguias in Djerba and the ksour.
  Wells, springs, aqueducts, cisterns: REAL OpenStreetMap features only.
  Monuments      Zaghouan water temple, La Malga, Aghlabid basins, Dougga, Cillium dam, El Guettar foggaras.

    .venv/bin/python vision-model/pipeline/mock_patrimoine_tunisie.py
Inputs: dataset/osm/tunisia_water_raw.json (Overpass), dataset/national/tun_adm1.geojson (geoBoundaries),
dataset/national/dem90/*.tif (Copernicus GLO-90), outputs/patrimoine_mock.geojson (Beni Khedache zone).
Writes outputs/patrimoine_tunisie.geojson and frontend/public/data/patrimoine_tunisie.geojson.
"""
from __future__ import annotations

import json
import math
import random
import re
from pathlib import Path

import numpy as np
import rasterio
from scipy.ndimage import uniform_filter
from shapely import STRtree
from shapely.geometry import Point, shape

ROOT = Path(__file__).resolve().parents[2]
VM = ROOT / "vision-model"
DS = VM / "dataset"
OUTS = [VM / "outputs" / "patrimoine_tunisie.geojson", ROOT / "frontend" / "public" / "data" / "patrimoine_tunisie.geojson"]
ZONE = (10.14, 33.20, 10.25, 33.29)  # Beni Khedache: AI catalogue + detailed local layer
rng = random.Random(20261120)
nrng = np.random.default_rng(20261120)

SRC = {
    "rapport": "Rapport national du secteur de l'eau 2022",
    "onagri": "ONAGRI, situation des barrages au 10/10/2025",
    "env": "Ministère de l'Environnement, stratégie des oasis",
    "wocat": "WOCAT (fiches Jessour, Tabia, Cistern)",
    "dem": "Copernicus DEM GLO-90",
}


def ha(x: float) -> str:
    return f"{x:,.0f} ha".replace(",", " ") if x >= 10 else f"{x:.1f} ha".replace(".", ",")


def mm3(x: float) -> str:
    return f"{x:,.1f} Mm³".replace(",", " ").replace(".", ",") if x >= 1 else f"{x * 1e6:,.0f} m³".replace(",", " ")


def num(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


# ------------------------------------------------------------------ governorates (point -> name, land check)
gov_feats = json.loads((DS / "national" / "tun_adm1.geojson").read_text())["features"]
gov_polys = [shape(f["geometry"]) for f in gov_feats]
gov_names = [f["properties"]["shapeName"] for f in gov_feats]
gov_tree = STRtree(gov_polys)


def gov_of(lon: float, lat: float) -> str | None:
    p = Point(lon, lat)
    for i in gov_tree.query(p):
        if gov_polys[i].contains(p):
            return gov_names[i]
    return None


def in_zone(lon: float, lat: float) -> bool:
    return ZONE[0] <= lon <= ZONE[2] and ZONE[1] <= lat <= ZONE[3]


def dist_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot((a[0] - b[0]) * 111_320 * math.cos(math.radians((a[1] + b[1]) / 2)), (a[1] - b[1]) * 110_574)


def offset(lon: float, lat: float, metres: float, bearing: float) -> tuple[float, float]:
    b = math.radians(bearing)
    return lon + metres * math.sin(b) / (111_320 * math.cos(math.radians(lat))), lat + metres * math.cos(b) / 110_574


class Grid:
    """Greedy spacing check on a coarse grid (fast min-distance thinning for thousands of points)."""

    def __init__(self, min_m: float):
        self.min_m, self.cell, self.cells = min_m, min_m / 111_000, {}

    def ok(self, p: tuple[float, float]) -> bool:
        cx, cy = int(p[0] / self.cell), int(p[1] / self.cell)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for q in self.cells.get((cx + dx, cy + dy), ()):
                    if dist_m(p, q) < self.min_m:
                        return False
        return True

    def add(self, p: tuple[float, float]) -> None:
        self.cells.setdefault((int(p[0] / self.cell), int(p[1] / self.cell)), []).append(p)


# ------------------------------------------------------------------ terrain: Copernicus 90 m tiles
class Terrain:
    def __init__(self, folder: Path):
        self.tiles = {}
        for f in folder.glob("*.tif"):
            m = re.search(r"N(\d+)_00_E(\d+)_00", f.name)
            self.tiles[(int(m.group(1)), int(m.group(2)))] = f
        self.cache: dict = {}

    def load(self, key):
        if key not in self.cache:
            with rasterio.open(self.tiles[key]) as r:
                z = r.read(1).astype(np.float32)
                tr = r.transform
            dy = 0.000833333 * 110_574
            dx = 0.000833333 * 111_320 * math.cos(math.radians(key[0] + 0.5))
            gy, gx = np.gradient(z, dy, dx)
            slope = np.degrees(np.arctan(np.hypot(gx, gy)))
            valley = z - uniform_filter(z, size=13)          # < 0 in talwegs (~1.1 km window)
            self.cache[key] = (z, slope, valley, tr)
        return self.cache[key]

    def candidates(self, cond, step: int = 3):
        """(lon, lat, z, slope, valley) for every `step`-th cell where cond(z, slope, valley) holds."""
        out = []
        for key in sorted(self.tiles):
            z, s, v, tr = self.load(key)
            zs, ss, vs = z[::step, ::step], s[::step, ::step], v[::step, ::step]
            rows, cols = np.nonzero(cond(zs, ss, vs))
            for r, c in zip(rows, cols):
                lon, lat = tr * (c * step + 0.5, r * step + 0.5)
                out.append((lon, lat, float(zs[r, c]), float(ss[r, c]), float(vs[r, c])))
        return out


terrain = Terrain(DS / "national" / "dem90")

# ------------------------------------------------------------------ OSM national features
raw = json.loads((DS / "osm" / "tunisia_water_raw.json").read_text())["elements"]
osm = []
for e in raw:
    t = e.get("tags", {})
    lon, lat = (e["lon"], e["lat"]) if "lon" in e else (e["center"]["lon"], e["center"]["lat"])
    osm.append((t, lon, lat, e.get("id")))
places = [(t.get("name:fr") or t.get("name") or "", lon, lat, t["place"]) for t, lon, lat, _ in osm if "place" in t]

features: list[dict] = []
counter: dict[str, int] = {}
PREFIX = {"barrage": "GB", "barrage_c": "BC", "lac": "LC", "jessr_sim": "JS", "tabia": "TB", "meskat": "MK", "majel": "MJ",
          "fesguia": "FE", "citerne": "CI", "puits": "PU", "source": "SO", "oasis": "OA", "foggara": "FG", "aqueduc": "AQ",
          "monument": "MO"}


def add(kind: str, lon: float, lat: float, name: str, condition: str, capacity_m3: float | None,
        facts: list[tuple[str, str]], basis: str, gov: str | None = None, sub: str | None = None) -> None:
    key = sub or kind
    counter[key] = counter.get(key, 0) + 1
    g = gov or gov_of(lon, lat) or "—"
    features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lon, 5), round(lat, 5)]},
                     "properties": {
                         "id": f"{PREFIX[key]}{counter[key]:04d}", "type": kind, "name": name, "condition": condition,
                         "capacity_m3": None if capacity_m3 is None else round(capacity_m3),
                         "lat": round(lat, 5), "lon": round(lon, 5), "region": g,
                         "facts": [[k, v] for k, v in facts], "basis": basis}})


def cond_from(w: tuple[float, float, float]) -> str:
    return rng.choices(["working", "degrading", "abandoned"], weights=w)[0]


# ================================================================== 1. LARGE DAMS (real list)
def dms(s: str) -> float:
    d, m, sec = [float(x) for x in re.findall(r"[\d.]+", s)]
    return d + m / 60 + sec / 3600


LARGE = [  # name, governorate, year, lat, lon (DMS from Wikipedia, or OSM decimal), ONAGRI capacity Mm3, oued
    ("Sidi Salem", "Béja", 1982, "36°35′27″", "9°23′51″", 581.339, "Medjerda"),
    ("Sidi El Barrak", "Béja", 1999, "37°01′32″", "8°56′11″", 286.379, "Oued Zouara"),
    ("Bou Heurtma", "Jendouba", 1976, "36°40′19″", "8°47′18″", 145.060, "Oued Bou Heurtma"),
    ("Sidi Saad", "Kairouan", 1982, "35°22′53″", "9°41′42″", 133.231, "Oued Zeroud"),
    ("Sejnane", "Bizerte", 1994, "37°10′29″", "9°26′57″", 132.573, "Oued Sejnane"),
    ("Joumine", "Bizerte", 1983, "36°59′28″", "9°36′49″", 119.242, "Oued Joumine"),
    ("Kasseb", "Béja", 1969, "36°45′41″", "9°00′09″", 77.051, "Oued Kasseb"),
    ("Nebhana", "Kairouan", 1969, "36°03′15″", "9°51′38″", 65.429, "Oued Nebhana"),
    ("El Kebir", "Jendouba", 2010, "36°53′00″", "8°41′23″", 64.401, "Oued El Kebir"),
    ("Barbara", "Jendouba", 1999, "36°44′02″", "8°32′08″", 60.550, "Oued Barbara"),
    ("Beni M'Tir", "Jendouba", 1953, "36°44′49″", "8°44′30″", 60.382, "Oued Ellil"),
    ("Mellègue", "Le Kef", 1956, "36°18′51″", "8°42′08″", 51.174, "Oued Mellègue"),
    ("Bir Mcherga", "Zaghouan", 1971, "36°30′41″", "10°00′37″", 41.642, "Oued Miliane"),
    ("El Melah", "Bizerte", 2017, "37°04′33″", "9°26′56″", 41.237, "Oued El Melah"),
    ("Tine", "Bizerte", 2017, "36°51′52″", "9°37′41″", 33.875, "Oued Tine"),
    ("Ziatine", "Bizerte", 2010, "37°10′28″", "9°11′31″", 33.327, "Oued Ziatine"),
    ("Siliana", "Siliana", 1991, "36°09′26″", "9°21′12″", 31.012, "Oued Siliana"),
    ("El Harka", "Bizerte", 2018, 37.2626, 9.5708, 30.330, "Oued El Harka"),
    ("Lebna", "Nabeul", 1986, "36°44′23″", "10°54′58″", 25.383, "Oued Lebna"),
    ("Rmel", "Zaghouan", None, 36.3315, 10.3606, 23.805, "Oued Rmel"),
    ("Sarrat", "Le Kef", 2016, "35°49′55″", "8°26′35″", 21.014, "Oued Sarrat"),
    ("Gamgoum", "Bizerte", 2010, "37°11′53″", "9°16′49″", 18.301, "Oued Gamgoum"),
    ("Ghezala", "Bizerte", 1984, "37°03′12″", "9°32′26″", 9.932, "Oued Ghezala"),
    ("El Abid", "Nabeul", 2002, "36°49′13″", "10°42′11″", 9.598, "Oued El Abid"),
    ("Sfissifa", "Kasserine", 2005, "35°20′38″", "9°04′24″", 7.696, "Oued Sfissifa"),
    ("Lakhmess", "Siliana", 1966, "35°59′58″", "9°28′31″", 5.680, "Oued Lakhmess"),
    ("El Masri", "Nabeul", 1968, "36°31′50″", "10°29′08″", 5.065, "Oued El Masri"),
    ("Bezirk", "Nabeul", 1959, "36°43′16″", "10°37′57″", 4.932, "Oued Bezirk"),
    ("Chiba", "Nabeul", 1963, "36°41′52″", "10°46′17″", 3.808, "Oued Chiba"),
    ("Rmil", "Siliana", None, 36.298, 9.5037, 1.997, "Oued Rmil"),
    ("El Haouareb", "Kairouan", 1989, "35°34′03″", "9°44′21″", None, "Oued Merguellil"),
    ("El Aroussia", "Manouba", 1957, "36°47′59″", "9°46′22″", None, "Medjerda (barrage de dérivation)"),
    ("Ghdir El Goulla", "Tunis", 1968, "36°46′59″", "10°03′37″", None, "Réservoir d'eau potable"),
    ("Sidi Aïch", "Gafsa", None, "34°44′48″", "8°44′56″", None, "Oued El Kebir (Gafsa)"),
]
large_pts = []
for name, gov, year, la, lo, cap, oued in LARGE:
    lat = la if isinstance(la, float) else dms(la)
    lon = lo if isinstance(lo, float) else dms(lo)
    large_pts.append((lon, lat))
    facts = [("Gouvernorat", gov), ("Cours d'eau", oued)]
    if year:
        facts.append(("Mise en service", f"{year} ({2026 - year} ans)"))
    facts.append(("Capacité estimée", mm3(cap) if cap else "non publiée"))
    if name == "Mellègue":
        facts.append(("Envasement", "≈ 80 % de la capacité initiale de 268 Mm³ perdue"))
        facts.append(("Actualité", "remplacé par le barrage de Mellègue supérieur, mise en eau prévue fin 2026"))
        condition = "degrading"
    else:
        condition = "working"
    facts.append(("Catégorie", "Grand barrage (1 des 37 du pays)"))
    where = "Wikipédia (Barrages de Tunisie)" if isinstance(la, str) else "OpenStreetMap"
    add("barrage", lon, lat, f"Barrage {name}", condition, cap * 1e6 if cap else None, facts,
        f"Position : {where}. Capacité : {SRC['onagri']}. Total national : {SRC['rapport']} (37 grands barrages, 2 313 Mm³).",
        gov, "barrage")


def near_large(p, m):
    return any(dist_m(p, q) < m for q in large_pts)


# ================================================================== 2. HILL DAMS (236) and 3. HILL LAKES (925)
dam_c, res_c = [], []
for t, lon, lat, oid in osm:
    if "place" in t or in_zone(lon, lat) or near_large((lon, lat), 3000):
        continue
    nm = t.get("name:fr") or t.get("name")
    if nm and re.search(r"SONEDE|station|forage|chateau|château|bassin de r|sebkh", nm, re.I):
        continue  # drinking-water infrastructure or salt flat, not a hill dam / lake
    if t.get("waterway") == "dam":
        if nm and "Cillium" in nm:
            continue  # Roman dam: monument below
        dam_c.append((lon, lat, nm))
    elif t.get("water") == "reservoir":
        res_c.append((lon, lat, nm))
rng.shuffle(dam_c)
rng.shuffle(res_c)

grid = Grid(400)
hill_dams = []
for lon, lat, nm in sorted(dam_c, key=lambda x: x[2] is None):   # real named dams first
    g = gov_of(lon, lat)
    if g and grid.ok((lon, lat)) and len(hill_dams) < 236:
        grid.add((lon, lat))
        hill_dams.append((lon, lat, nm, g))
caps = nrng.lognormal(0, 0.8, len(hill_dams))
caps = caps / caps.sum() * 294e6 * len(hill_dams) / 236          # official total 294 Mm3 for 236 dams
for (lon, lat, nm, g), cap in zip(hill_dams, caps):
    year = rng.randint(1985, 2018)
    silt = float(np.clip(nrng.beta(2, 5), 0.02, 0.9))
    condition = "working" if silt < 0.3 else "degrading" if silt < 0.6 else "abandoned"
    if nm and nm.isascii():
        name = nm if nm.lower().startswith("barrage") else f"Barrage {nm}"
    else:
        name = f"Barrage collinaire · {g}"
    add("barrage", lon, lat, name, condition, cap, [
        ("Gouvernorat", g), ("Catégorie", "Barrage collinaire (1 des 236 du pays)"),
        ("Capacité", mm3(cap / 1e6)), ("Mise en service", f"vers {year}"),
        ("Envasement estimé", f"{silt * 100:.0f} %"),
        ("Usages", "irrigation de périmètres, abreuvement, recharge de la nappe"),
    ], f"Position : OpenStreetMap{' (nom réel)' if nm else ''}. Nombre et capacité totale calibrés sur le "
       f"{SRC['rapport']} (236 barrages collinaires, 294 Mm³) ; valeurs individuelles estimées.", g, "barrage_c")

lakes = []
lgrid = Grid(250)
for p in large_pts + [(d[0], d[1]) for d in hill_dams]:
    lgrid.add(p)
for lon, lat, nm in res_c + [d for d in dam_c]:
    g = gov_of(lon, lat)
    if g and lgrid.ok((lon, lat)) and len(lakes) < 925:
        lgrid.add((lon, lat))
        lakes.append((lon, lat, nm, g, True))
# OSM does not map every hill lake: complete the official 925 at valley heads of the centre (DEM)
LAKE_GOVS = {"Siliana", "Zaghouan", "Kairouan", "Kasserine", "Sidi Bouzid", "Le Kef", "Sousse", "Gafsa", "Nabeul"}
extra = terrain.candidates(lambda z, s, v: (z > 150) & (z < 900) & (s > 2) & (s < 12) & (v < -8))
rng.shuffle(extra)
for lon, lat, z, sl, v in extra:
    if len(lakes) >= 925:
        break
    g = gov_of(lon, lat)
    if g in LAKE_GOVS and lgrid.ok((lon, lat)) and not in_zone(lon, lat):
        lgrid.add((lon, lat))
        lakes.append((lon, lat, None, g, False))
cap0 = nrng.lognormal(0, 0.7, len(lakes))
cap0 = cap0 / cap0.sum() * 96e6 * len(lakes) / 925                  # 96 Mm3 initial for 925 lakes
silt = np.clip(nrng.beta(2.2, 2.2, len(lakes)), 0.03, 0.97)          # mean ~0.5 -> ~48 Mm3 today
for (lon, lat, nm, g, real), c0, s in zip(lakes, cap0, silt):
    now = float(c0 * (1 - s))
    condition = "working" if s < 0.35 else "degrading" if s < 0.7 else "abandoned"
    year = rng.randint(1990, 2012)
    name = nm if nm and nm.isascii() and "lac" in nm.lower() else f"Lac collinaire · {g}"
    add("lac", lon, lat, name, condition, now, [
        ("Gouvernorat", g), ("Catégorie", "Lac collinaire (1 des 925 du pays)"),
        ("Capacité initiale", f"{num(c0)} m³"), ("Capacité actuelle", f"{num(now)} m³"),
        ("Envasement", f"{s * 100:.0f} %"), ("Construit", f"vers {year}"),
        ("Surface irrigable", ha(now / 48e6 * 11_000)),
        ("Rôle", "capter le ruissellement en tête de bassin et protéger les barrages en aval de l'envasement"),
    ], f"{'Position : OpenStreetMap' if real else 'Localisation estimée : tête de vallée (MNT ' + SRC['dem'] + ')'}. "
       f"Nombre et capacités calibrés sur le {SRC['rapport']} (925 lacs, 96 Mm³ à "
       f"l'origine, ~48 Mm³ aujourd'hui) ; valeurs individuelles estimées.", g, "lac")

# ================================================================== 4. MONUMENTS
MONUMENTS = [
    ("aqueduc", 10.137, 36.396, "Temple des Eaux de Zaghouan", "working", None, [
        ("Gouvernorat", "Zaghouan"), ("Époque", "romaine, IIe siècle (empereur Hadrien)"),
        ("Rôle", "nymphée captant les sources du djebel Zaghouan, départ de l'aqueduc vers Carthage"),
        ("Longueur de l'aqueduc", "≈ 132 km"), ("Statut", "site patrimonial, visitable")]),
    ("citerne", 10.318, 36.858, "Citernes de La Malga (Carthage)", "abandoned", 50_000, [
        ("Gouvernorat", "Tunis"), ("Époque", "romaine, IIe siècle"),
        ("Rôle", "terminus de l'aqueduc de Zaghouan, plus grand ensemble de citernes de Carthage"),
        ("Statut", "vestige, site de Carthage (UNESCO)")]),
    ("citerne", 10.095, 35.687, "Bassins des Aghlabides (Kairouan)", "working", 68_000, [
        ("Gouvernorat", "Kairouan"), ("Époque", "aghlabide, IXe siècle"),
        ("Rôle", "deux bassins circulaires reliés qui stockaient l'eau de la ville"),
        ("Statut", "monument restauré, Kairouan (UNESCO)")]),
    ("citerne", 9.221, 36.424, "Citernes d'Aïn el Hammam (Dougga)", "abandoned", 6_000, [
        ("Gouvernorat", "Béja"), ("Époque", "romaine"), ("Rôle", "citernes voûtées alimentant la cité antique"),
        ("Statut", "vestige, site de Dougga (UNESCO)")]),
    ("barrage", 8.8012, 35.1635, "Barrage romain de Cillium (Kasserine)", "abandoned", None, [
        ("Gouvernorat", "Kasserine"), ("Époque", "romaine"),
        ("Rôle", "barrage-poids sur l'oued Derb qui alimentait la cité de Cillium"), ("Statut", "vestige")]),
    ("foggara", 8.950, 34.340, "Foggaras d'El Guettar", "abandoned", None, [
        ("Gouvernorat", "Gafsa"), ("Époque", "médiévale"),
        ("Rôle", "galeries drainantes amenant la nappe par gravité jusqu'à l'oasis"),
        ("Statut", "en grande partie taries par la baisse de la nappe")]),
]
for kind, lon, lat, name, c, cap, facts in MONUMENTS:
    add(kind, lon, lat, name, c, cap, facts, "Ouvrage connu ; position approximative.", dict(facts)["Gouvernorat"], "monument")

# ================================================================== 5. OASES (210, by governorate area share)
OASIS_GOV = {"Kébili": (0.49, 131), "Tozeur": (0.24, 201), "Gabès": (0.21, 64), "Gafsa": (0.06, 131)}  # share, palms/ha
TOTAL_HA, N_OASES = 40_803, 210
NAMED_OASES = [("Tozeur", 8.133, 33.920, "système d'Ibn Chabbat : partage de l'eau des sources par séguias depuis le XIIIe siècle"),
               ("Nefta", 7.877, 33.873, "la « Corbeille » : cirque de sources aujourd'hui en forte baisse"),
               ("Gabès", 10.080, 33.880, "seule oasis littorale de Méditerranée, nappe surexploitée"),
               ("Chebika", 7.937, 34.320, "oasis de montagne alimentée par une source en cascade"),
               ("Tamerza", 7.940, 34.385, "oasis de montagne, ancien village abandonné après les crues de 1969"),
               ("Douz", 9.020, 33.457, "porte du Sahara, palmeraie de deglet nour"),
               ("Kébili", 8.970, 33.705, "palmeraies du Nefzaoua irriguées par forages et sources")]
oasis_towns = {g: [] for g in OASIS_GOV}
for name, lon, lat, plc in places:
    g = gov_of(lon, lat)
    if g in oasis_towns and name and name.isascii():
        oasis_towns[g].append((name, lon, lat))
og = Grid(1100)
made = {g: 0 for g in OASIS_GOV}
for name, lon, lat, about in NAMED_OASES:
    g = gov_of(lon, lat) or ("Tozeur" if lon < 8.5 else "Gabès")
    if g not in made:
        continue
    og.add((lon, lat))
    made[g] += 1
    area = TOTAL_HA * OASIS_GOV[g][0] / round(N_OASES * OASIS_GOV[g][0]) * rng.uniform(1.5, 3)
    add("oasis", lon, lat, f"Oasis de {name}", "degrading", None, [
        ("Gouvernorat", g), ("Surface estimée", ha(area)), ("Palmiers estimés", num(area * OASIS_GOV[g][1])),
        ("Particularité", about), ("Ressource en eau", "sources et forages, nappe en baisse"),
    ], f"Oasis réelle ; surfaces calibrées sur {SRC['env']} (210 oasis, 40 803 ha).", g, "oasis")
for g, (share, dens) in OASIS_GOV.items():
    target = round(N_OASES * share)
    towns = oasis_towns[g][:]
    rng.shuffle(towns)
    i = 0
    while towns and made[g] < target and i < len(towns) * 30:
        name, tlon, tlat = towns[i % len(towns)]
        i += 1
        lon, lat = offset(tlon, tlat, rng.uniform(300, 3000), rng.uniform(0, 360))
        if gov_of(lon, lat) != g or not og.ok((lon, lat)):
            continue
        og.add((lon, lat))
        made[g] += 1
        area = TOTAL_HA * share / target * float(nrng.lognormal(0, 0.6))
        trad = rng.random() < 0.37                                       # 37 % traditional (by area)
        add("oasis", lon, lat, f"Oasis · {name}", cond_from((2, 6, 2) if trad else (6, 3, 1)), None, [
            ("Gouvernorat", g), ("Type", "traditionnelle (étagée, séguias)" if trad else "moderne (forages, irrigation localisée)"),
            ("Surface estimée", ha(area)), ("Palmiers estimés", num(area * dens)),
            ("Densité moyenne du gouvernorat", f"{dens} palmiers/ha"),
            ("Ressource en eau", "nappes profondes (forages) et sources"),
        ], f"Localisation estimée près de {name} (OpenStreetMap). Nombre et surfaces calibrés sur {SRC['env']} "
           f"(210 oasis, 40 803 ha ; Kébili 49 %, Tozeur 24 %, Gabès 21 %, Gafsa 6 %).", g, "oasis")

# ================================================================== 6. TERRAIN-BASED TRADITIONAL STRUCTURES
RAIN = {"Médenine": 180, "Tataouine": 120, "Gabès": 170, "Kairouan": 300, "Sidi Bouzid": 230, "Gafsa": 160,
        "Kasserine": 300, "Sfax": 200, "Sousse": 330, "Monastir": 340, "Mahdia": 310, "Kébili": 90, "Tozeur": 90}


def place(govs, cond, spacing, target, maker):
    cand = terrain.candidates(cond)
    rng.shuffle(cand)
    gr = Grid(spacing)
    n = 0
    for lon, lat, z, s, v in cand:
        if n >= target:
            break
        if in_zone(lon, lat) or not gr.ok((lon, lat)):
            continue
        g = gov_of(lon, lat)
        if g not in govs:
            continue
        gr.add((lon, lat))
        maker(lon, lat, z, s, v, g)
        n += 1
    return n


def jessr(lon, lat, z, s, v, g):
    dikes = rng.randint(6, 40)
    terrace = dikes * rng.uniform(0.08, 0.25)                       # ha of terraces behind the dikes
    catch = terrace * rng.uniform(5, 15)                            # impluvium ~5-15 x terrace
    rain = RAIN.get(g, 150)
    vol = catch * 1e4 * rain / 1000 * 0.2
    massif = "massif de Matmata" if g == "Gabès" else "monts du Dahar"
    add("jessr_sim", lon, lat, f"Jessour · {massif} ({g})", cond_from((4.5, 3, 2.5)), vol, [
        ("Gouvernorat", g), ("Altitude", f"{z:.0f} m"), ("Digues estimées", str(dikes)),
        ("Terrasses cultivées", ha(terrace)), ("Impluvium", ha(catch)), ("Pluie annuelle", f"≈ {rain} mm"),
        ("Eau retenue / an", f"{num(vol)} m³ (ruissellement 0,2)"),
        ("Cultures", "oliviers, figuiers, palmiers dattiers, orge"),
    ], f"Localisation estimée : talweg (MNT {SRC['dem']}) {'du massif de Matmata' if g == 'Gabès' else 'des monts du Dahar'} entre 250 et 700 m, comme décrit par "
       f"{SRC['wocat']}. Non vérifié sur le terrain.", g, "jessr_sim")


def tabia(lon, lat, z, s, v, g):
    length = rng.uniform(50, 150)
    catch = rng.uniform(0.5, 3)
    rain = RAIN.get(g, 200)
    add("tabia", lon, lat, f"Tabia · piémont ({g})", cond_from((4, 3, 3)), catch * 1e4 * rain / 1000 * 0.2, [
        ("Gouvernorat", g), ("Longueur", f"{length:.0f} m"), ("Hauteur", f"{rng.uniform(1, 2):.1f} m".replace(".", ",")),
        ("Pente du terrain", f"{s:.1f}°".replace(".", ",")), ("Altitude", f"{z:.0f} m"), ("Impluvium", ha(catch)),
        ("Pluie annuelle", f"≈ {rain} mm"), ("Cultures", "oliviers, orge, amandiers"),
    ], f"Localisation estimée : piémont 1–5° entre 60 et 400 m (MNT {SRC['dem']}), dimensions selon {SRC['wocat']}. "
       f"Non vérifié sur le terrain.", g, "tabia")


def meskat(lon, lat, z, s, v, g):
    manga = rng.uniform(0.5, 3)
    ratio = rng.uniform(1.5, 3)
    add("meskat", lon, lat, f"Meskat · {g}", cond_from((3, 4, 3)), None, [
        ("Gouvernorat", g), ("Manga (champ d'oliviers)", ha(manga)), ("Meskat (impluvium)", ha(manga * ratio)),
        ("Rapport impluvium / champ", f"{ratio:.1f} : 1".replace(".", ",")), ("Oliviers estimés", num(manga * rng.uniform(35, 60))),
        ("Pente du terrain", f"{s:.1f}°".replace(".", ",")), ("Pluie annuelle", f"≈ {RAIN.get(g, 320)} mm"),
        ("Menace", "urbanisation et labour des impluviums"),
    ], f"Localisation estimée : pente douce 1–6° du Sahel (MNT {SRC['dem']}). Non vérifié sur le terrain.", g, "meskat")


n_j = place({"Médenine", "Tataouine", "Gabès"},
            lambda z, s, v: (z > 250) & (z < 700) & (s > 2) & (s < 25) & (v < -12), 1200, 1100, jessr)
n_t = place({"Médenine", "Tataouine", "Gabès", "Sidi Bouzid", "Kairouan", "Gafsa", "Kasserine", "Sfax"},
            lambda z, s, v: (z > 60) & (z < 400) & (s >= 1) & (s <= 5), 2500, 750, tabia)
n_m = place({"Sousse", "Monastir", "Mahdia"},
            lambda z, s, v: (z > 15) & (z < 200) & (s >= 1) & (s <= 6), 1200, 600, meskat)

# ================================================================== 7. MAJELS & FESGUIAS near real villages
MAJEL_GOVS = {"Médenine": 3, "Tataouine": 3, "Gabès": 2, "Kébili": 1, "Kairouan": 2, "Sidi Bouzid": 2, "Sfax": 2,
              "Gafsa": 1, "Kasserine": 1}
mg = Grid(350)
for name, tlon, tlat, plc in places:
    if not name or in_zone(tlon, tlat):
        continue
    g = gov_of(tlon, tlat)
    djerba = 33.62 <= tlat <= 33.95 and 10.72 <= tlon <= 11.10
    n_maj = 3 if djerba else MAJEL_GOVS.get(g, 0)
    n_fes = rng.randint(2, 4) if djerba else (1 if g in ("Médenine", "Tataouine") and rng.random() < 0.5 else 0)
    label = name if name.isascii() else (g or "")
    for kind, n in (("majel", n_maj), ("fesguia", n_fes)):
        for _ in range(n):
            lon, lat = offset(tlon, tlat, rng.uniform(150, 1500), rng.uniform(0, 360))
            if not g or gov_of(lon, lat) != g or not mg.ok((lon, lat)):
                continue
            mg.add((lon, lat))
            if kind == "majel":
                vol, imp = rng.uniform(15, 80), rng.uniform(200, 2000)
                add("majel", lon, lat, f"Majel · {label}", cond_from((6, 3, 1)), vol, [
                    ("Gouvernorat", g), ("Volume", f"{vol:.0f} m³"), ("Impluvium", f"{imp:.0f} m²"),
                    ("Usage", "eau de boisson, bétail, appoint d'irrigation"), ("Statut", "privé (familial)"),
                    ("Remplissage possible / an", f"≈ {imp * RAIN.get(g, 200) / 1000 * 0.6:.0f} m³"),
                ], f"Localisation estimée près de {label} (OpenStreetMap), selon {SRC['wocat']}. Non vérifié sur le terrain.", g, "majel")
            else:
                vol = rng.uniform(80, 600)
                add("fesguia", lon, lat, f"Fesguia · {label}", cond_from((3, 4, 3)), vol, [
                    ("Gouvernorat", g), ("Volume", f"{vol:.0f} m³"), ("Usage", "réservoir collectif du village ou du ksar"),
                    ("Construction", "bassin maçonné, souvent voûté"),
                    ("Contexte", "Djerba : citernes encore construites aujourd'hui face à la sécheresse" if djerba else "lié au ksar"),
                ], f"Localisation estimée près de {label} (OpenStreetMap), selon {SRC['wocat']}. Non vérifié sur le terrain.", g, "fesguia")

# ================================================================== 8. REAL OSM: cisterns, wells, springs, aqueducts
for t, lon, lat, oid in osm:
    if "place" in t or in_zone(lon, lat):
        continue
    g = gov_of(lon, lat)
    if not g:
        continue
    nm = t.get("name:fr") or t.get("name")
    nm = nm if nm and nm.isascii() else None
    if t.get("man_made") in ("cistern", "reservoir_covered"):
        old = "historic" in t or "ruins" in t
        add("citerne", lon, lat, nm or ("Citerne ancienne" if old else "Réservoir couvert"), "abandoned" if old else "working",
            None, [("Gouvernorat", g), ("Type", "citerne historique" if old else "réservoir couvert d'eau potable"),
                   ("Référence", f"OSM {oid}")], "Ouvrage réel recensé dans OpenStreetMap. État indicatif.", g, "citerne")
    elif t.get("man_made") == "water_well":
        add("puits", lon, lat, nm or "Puits", "working", None, [("Gouvernorat", g), ("Type", "puits"), ("Référence", f"OSM {oid}")],
            "Ouvrage réel recensé dans OpenStreetMap. État indicatif.", g, "puits")
    elif t.get("natural") == "spring":
        add("source", lon, lat, nm or "Source", "working", None, [("Gouvernorat", g), ("Type", "source (aïn)"), ("Référence", f"OSM {oid}")],
            "Source réelle recensée dans OpenStreetMap. Débit non connu.", g, "source")
    elif t.get("historic") == "aqueduct":
        add("aqueduc", lon, lat, nm or "Aqueduc (vestige)", "abandoned", None,
            [("Gouvernorat", g), ("Type", "vestige d'aqueduc"), ("Référence", f"OSM {oid}")],
            "Vestige réel recensé dans OpenStreetMap.", g, "aqueduc")

# ================================================================== 9. merge the detailed Beni Khedache layer
for f in json.loads((VM / "outputs" / "patrimoine_mock.geojson").read_text())["features"]:
    p = f["properties"]
    facts = [["Gouvernorat", "Médenine"], ["Description", p.get("detail", "")], ["Époque", p.get("era", "")]]
    if p.get("capacity_m3"):
        facts.append(["Capacité", f"{num(p['capacity_m3'])} m³"])
    if p.get("elevation_m"):
        facts.append(["Altitude", f"{p['elevation_m']} m"])
    f["properties"] = {k: p[k] for k in ("id", "type", "name", "condition", "capacity_m3", "lat", "lon", "basis")}
    f["properties"].update(region="Médenine", facts=facts)
    features.append(f)

counts: dict[str, int] = {}
for f in features:
    counts[f["properties"]["type"]] = counts.get(f["properties"]["type"], 0) + 1
out = {"type": "FeatureCollection", "metadata": {
    "counts": counts, "by_category": counter, "zone_ia": ZONE,
    "official": {"grands_barrages": 37, "barrages_collinaires": 236, "lacs_collinaires": 925, "oasis": 210},
}, "features": features}
for path in OUTS:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
print(len(features), "features")
print("by category:", counter)
print(f"jessour systems {n_j}, tabias {n_t}, meskat {n_m}")
