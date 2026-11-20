"""Supervisor logic of signaux-service: zone signals before detection, dike signals after.

Everything is computed from the outputs of the signaux batch pipeline (../../signaux), loaded once at
start-up. No network call and no geo stack: the pipeline already scored every dike of the covered zone
from the same satellite imagery, so a live detection is matched to its catalogued dike; a dike the
pipeline never saw gets values estimated from its neighbours, and says so.
"""
from __future__ import annotations

import csv
import json
import math
import re
import statistics
from dataclasses import dataclass
from pathlib import Path

import yaml

# One model tile: 640 px at zoom 18 (Web Mercator), the scale YOLO was trained on.
TILE_PX = 640
MERC_PX = 0.5971642834779395  # metres (EPSG:3857 units) per pixel at zoom 18
R_EARTH = 6378137.0

MATCH_M = 30          # a live detection this close to a catalogued dike is the same dike
NEIGHBOUR_M = 500     # radius for the estimates of a new dike
NEIGHBOUR_K = 8
ZONE_CONTEXT_M = 1000  # used for zone statistics when the zone itself has few known dikes

CONDITION = {"green": "working", "orange": "degrading", "red": "abandoned"}
WORKS = ("repair_now", "restore", "rebuild")  # actions that cost works (maintain = yearly upkeep only)

ACTION_FR = {
    "repair_now": "Encore verte mais elle s'assèche : réparer maintenant.",
    "maintain": "Elle fonctionne : continuer l'entretien.",
    "restore": "Elle se dégrade mais l'eau est toujours là : la restaurer.",
    "rebuild": "Abandonnée mais l'eau est toujours là : la reconstruire.",
    "alternative": "L'eau ne sera pas assez fiable : une citerne (majel) est un meilleur pari.",
    "field_check": "Aucune donnée autour : à vérifier sur le terrain.",
    "restore_unknown": "État inconnu, mais l'eau est là : la restaurer si le terrain confirme la digue.",
    "alternative_unknown": "État inconnu et eau peu fiable autour : une citerne (majel) est un meilleur pari.",
}


# ------------------------------------------------------------------ geometry
def to_merc(lon: float, lat: float) -> tuple[float, float]:
    x = math.radians(lon) * R_EARTH
    y = math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * R_EARTH
    return x, y


def to_lonlat(x: float, y: float) -> tuple[float, float]:
    return math.degrees(x / R_EARTH), math.degrees(2 * math.atan(math.exp(y / R_EARTH)) - math.pi / 2)


def zone_at(lat: float, lon: float) -> dict:
    """Square zone of one model tile centred on the point."""
    cx, cy = to_merc(lon, lat)
    half = TILE_PX * MERC_PX / 2
    w, s = to_lonlat(cx - half, cy - half)
    e, n = to_lonlat(cx + half, cy + half)
    size = TILE_PX * MERC_PX * math.cos(math.radians(lat))
    r = lambda v: round(v, 6)  # noqa: E731
    return {"lat": r(lat), "lon": r(lon), "bbox": [r(w), r(s), r(e), r(n)], "sizeM": round(size)}


def dist_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    k = 111_320.0
    dx = (lon2 - lon1) * k * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, (lat2 - lat1) * k)


# ------------------------------------------------------------------ data
def _num(v):
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _fmt(v: float) -> str:
    """French number: 1 448 (narrow no-break space as thousands separator)."""
    return f"{v:,.0f}".replace(",", "\u202f")


def _years(n: float) -> str:
    return f"{n:.0f} année{'s' if n >= 2 else ''} sur 10"


def _pct(v: float) -> str:
    return f"{v * 100:.0f} %"


def _median(vals):
    vals = [v for v in vals if v is not None]
    return statistics.median(vals) if vals else None


@dataclass
class Data:
    cfg: dict
    points: list[dict]                  # scored jessour (properties + lat/lon)
    rain_by_series: dict[str, list[dict]]
    series_of: dict[str, str]
    outlook: dict[int, dict]            # ssp245 zone outlook by year
    trust: dict[str, dict]              # trust report rows by check label
    high_conf: float

    @classmethod
    def load(cls, root: Path, high_conf: float) -> "Data":
        cfg = yaml.safe_load((root / "config.yaml").read_text())
        raw = (root / "outputs" / "jessour_scored.geojson").read_text()
        raw = re.sub(r":\s*-?(NaN|Infinity)\b", ": null", raw)
        points = [f["properties"] for f in json.loads(raw)["features"]]
        rain: dict[str, list[dict]] = {}
        with open(root / "data" / "processed" / "rain_yearly.csv") as f:
            for row in csv.DictReader(f):
                rain.setdefault(row["series_id"], []).append({"year": int(row["hy"]), "mm": round(float(row["rain_mm"]), 1)})
        with open(root / "data" / "processed" / "rain_series_map.csv") as f:
            series_of = {row["jessr_id"]: row["series_id"] for row in csv.DictReader(f)}
        outlook = {}
        p = root / "outputs" / "outlook_zone.csv"
        if p.exists():
            with open(p) as f:
                for row in csv.DictReader(f):
                    if row["scenario"] == cfg["cmip6"]["main_scenario"]:
                        outlook[int(row["year"])] = row
        trust = {}
        p = root / "outputs" / "qc" / "trust_report.csv"
        if p.exists():
            with open(p) as f:
                trust = {row["check"]: row for row in csv.DictReader(f)}
        return cls(cfg, points, rain, series_of, outlook, trust, high_conf)

    @property
    def bbox(self) -> list[float]:
        return self.cfg["bbox"]

    def covered(self, lat: float, lon: float) -> bool:
        w, s, e, n = self.bbox
        return w <= lon <= e and s <= lat <= n

    def near(self, lat: float, lon: float, radius: float, k: int | None = None) -> list[tuple[float, dict]]:
        out = []
        dlat = radius / 111_320
        for p in self.points:
            if abs(p["lat"] - lat) > dlat or abs(p["lon"] - lon) > dlat / max(math.cos(math.radians(lat)), 0.1):
                continue
            d = dist_m(lat, lon, p["lat"], p["lon"])
            if d <= radius:
                out.append((d, p))
        out.sort(key=lambda t: t[0])
        return out[:k] if k else out

    def precision(self) -> float | None:
        row = self.trust.get("detections that are real dikes (precision)")
        return _num(row["value"]) if row else None


# ------------------------------------------------------------------ zone signals (before YOLO)
def _water_status(years):
    if years is None:
        return "info"
    return "good" if years >= 7 else "warn" if years >= 4 else "bad"


def _budget_signal(ctx: list[dict], ctx_txt: str, budget: float) -> dict | None:
    """How many of the zone's known dikes the budget could restore, cheapest works first."""
    costs = sorted(c for p in ctx if p.get("recommended_action") in WORKS and (c := _num(p.get("cost_estimate_tnd"))))
    if not costs:
        return {"key": "budget", "label": "Budget", "value": f"{_fmt(budget)} TND", "status": "info",
                "detail": f"Aucune digue à restaurer connue {ctx_txt} : le budget sera évalué sur les digues détectées."}
    n, spent = 0, 0.0
    for c in costs:
        if spent + c > budget:
            break
        n, spent = n + 1, spent + c
    median = statistics.median(costs)
    if n == 0:
        return {"key": "budget", "label": "Budget", "value": f"{_fmt(budget)} TND", "status": "warn",
                "detail": f"Inférieur à la réparation la moins chère {ctx_txt} ({_fmt(costs[0])} TND)."}
    total = sum(costs)
    return {"key": "budget", "label": "Budget", "value": f"≈ {n} digue{'s' if n > 1 else ''} finançable{'s' if n > 1 else ''}",
            "status": "good",
            "detail": f"{_fmt(budget)} TND couvrent {n} des {len(costs)} digues à restaurer {ctx_txt} "
                      f"(coût médian {_fmt(median)} TND, {_fmt(total)} TND pour toutes)."}


def zone_signals(data: Data, lat: float, lon: float, budget: float | None = None) -> dict:
    zone = zone_at(lat, lon)
    w, s, e, n = zone["bbox"]
    signals: list[dict] = []
    reasons: list[str] = []

    if not data.covered(lat, lon):
        bw, bs, be, bn = data.bbox
        signals.append({"key": "coverage", "label": "Couverture des données", "value": "Hors zone", "status": "bad",
                        "detail": f"Les signaux (pluie, végétation, eau) n'existent que pour Beni Khedache "
                                  f"({bs}–{bn}° N, {bw}–{be}° E). Ailleurs, le superviseur ne peut rien garantir."})
        return {"zone": zone, "covered": False, "verdict": "no_go",
                "reasons": ["Zone hors de la couverture des données : aucun signal fiable."],
                "signals": signals, "rainSeries": [], "knownJessour": 0, "source": "signaux pipeline outputs"}

    signals.append({"key": "coverage", "label": "Couverture des données", "value": "Couverte", "status": "good",
                    "detail": "Pluie CHIRPS 1991–2025, Sentinel-2 2018–2026, relief Copernicus et climat CMIP6 disponibles."})

    inside = [p for p in data.points if w <= p["lon"] <= e and s <= p["lat"] <= n]
    ctx = inside if len(inside) >= 3 else [p for _, p in data.near(lat, lon, ZONE_CONTEXT_M)]
    ctx_txt = "dans la zone" if ctx is inside else f"à moins de {ZONE_CONTEXT_M // 1000} km"

    # 1. known dikes
    nk = len(inside)
    conds = {c: sum(1 for p in inside if p.get("condition") == c) for c in ("green", "orange", "red")}
    if nk:
        detail = (f"{conds['green']} fonctionnelles, {conds['orange']} en dégradation, {conds['red']} abandonnées "
                  f"selon la végétation Sentinel-2.")
    else:
        detail = "Aucune digue connue ici : le modèle risque de ne rien trouver (ou de confondre murs et pistes)."
    signals.append({"key": "known", "label": "Jessour déjà connus", "value": f"{nk}",
                    "status": "good" if nk >= 3 else "warn", "detail": detail})
    if nk == 0:
        reasons.append("Aucune digue connue dans cette zone.")

    # 2. rain
    rain = _median([_num(p.get("rain_mean_mm")) for p in ctx])
    trend = _median([_num(p.get("rain_trend_mm_decade")) for p in ctx])
    signif = sum(1 for p in ctx if p.get("rain_trend_signif")) > len(ctx) / 2 if ctx else False
    if rain is not None:
        tr = f"{trend:+.1f} mm par décennie" if trend is not None else "tendance inconnue"
        signals.append({"key": "rain", "label": "Pluie", "value": f"{rain:.0f} mm/an",
                        "status": "warn" if (signif and (trend or 0) < 0) else "info",
                        "detail": f"Moyenne 1991–2025, {tr}" + (" (significative)." if signif else " (non significative).")})

    # 3. water today and in 2030
    yrs = _median([_num(p.get("years_out_of_10")) for p in ctx])
    yrs30 = _median([_num(p.get("years_out_of_10_2030")) for p in ctx])
    if yrs is not None:
        signals.append({"key": "water", "label": "Eau fiable aujourd'hui", "value": _years(yrs),
                        "status": _water_status(yrs),
                        "detail": f"Années où une digue type {ctx_txt} reçoit assez d'eau pour sa terrasse (médiane)."})
        if yrs < 4:
            reasons.append("L'eau des digues voisines est peu fiable.")
    if yrs30 is not None:
        o = data.outlook.get(data.cfg["horizon"]["year"])
        rc = _num(o["rain_change_pct"]) if o else None
        rc_txt = f" Pluie projetée {rc:+.0f} % (CMIP6, SSP2-4.5)." if rc is not None else ""
        signals.append({"key": "outlook", "label": "Horizon 2030", "value": _years(yrs30),
                        "status": _water_status(yrs30),
                        "detail": "Même indicateur avec le climat projeté pour 2030." + rc_txt})

    # 4. vegetation
    if ctx:
        bad = sum(1 for p in ctx if p.get("condition") in ("orange", "red")) / len(ctx)
        signals.append({"key": "vegetation", "label": "Végétation des terrasses", "value": f"{_pct(bad)} en recul",
                        "status": "warn" if bad > 0.6 else "info",
                        "detail": f"Part des digues {ctx_txt} dont la terrasse verdit moins qu'avant (NDVI 2018→2026)."})

    # 5. terrain
    slope = _median([_num(p.get("slope_mean_deg")) for p in ctx])
    elev = _median([_num(p.get("elevation_m")) for p in ctx])
    if slope is not None:
        signals.append({"key": "terrain", "label": "Relief", "value": f"pente {slope:.0f}°",
                        "status": "info", "detail": f"Altitude ≈ {elev:.0f} m. Les jessour barrent les oueds des pentes du Dahar."
                        if elev is not None else "Les jessour barrent les oueds des pentes du Dahar."})

    # 6. trust in the detector
    prec = data.precision()
    if prec is not None:
        signals.append({"key": "model", "label": "Fiabilité du détecteur", "value": f"≈ {_pct(prec)} de vraies digues",
                        "status": "warn",
                        "detail": "Validation croisée du modèle vision : une partie des détections sont des maisons, murs ou "
                                  "pistes. Vous validerez chaque digue après l'analyse."})

    # 7. budget (dinars tunisiens)
    if budget:
        sig = _budget_signal(ctx, ctx_txt, budget)
        if sig:
            signals.append(sig)
            if sig["status"] == "warn":
                reasons.append("Le budget ne couvre aucune réparation connue dans la zone.")

    # rain series of the zone's CHIRPS cell
    series = []
    nearest = data.near(lat, lon, 5000, k=1)
    if nearest:
        sid = data.series_of.get(nearest[0][1]["jessr_id"])
        series = data.rain_by_series.get(sid, [])

    verdict = "caution" if reasons else "go"
    if verdict == "go":
        reasons.append("Zone couverte, digues connues et eau suffisante : l'analyse est utile.")
    return {"zone": zone, "covered": True, "verdict": verdict, "reasons": reasons, "signals": signals,
            "rainSeries": series, "knownJessour": nk, "source": "signaux pipeline outputs"}


# ------------------------------------------------------------------ dike signals (after YOLO)
def _gain_estimate(cfg: dict, length_m: float, runoff_p80: float | None, rain_mm: float | None, action: str):
    """Same chain as signaux/src/11_gain.py (P80 case) and cost_model.py method A, for one new dike."""
    g, fc = cfg["gain"], cfg["finance"]
    if runoff_p80 is None or rain_mm is None or action not in ("restore", "rebuild", "repair_now", "maintain"):
        return None, None, None
    area = length_m * g["terrace_depth_m"]
    m = fc["method_a"]
    per_ha = lambda part: part["labour_days"] * m["wage_tnd_day"] + (part["plants_tnd"] + part["material_tnd"]) * m["inflation_factor"]  # noqa: E731
    ha = area / 10_000
    cost = fc["share_of_establishment"].get(action, 0.0) * per_ha(m["establishment"]) * ha
    maint = per_ha(m["maintenance_year"]) * ha
    usable = min(runoff_p80 + rain_mm / 1000 * area, area * g["crop_need_mm"] / 1000)
    oil = usable * g["water_productivity_kg_m3"] * g["oil_yield"]
    net = oil * g["oil_price_tnd_kg"] * (1 - g["harvest_cost_share"]) - maint
    payback = None
    if net > 0:
        ramp = (list(g["replant_ramp"]) + [1.0] * g["lifetime_years"]) if action in ("restore", "rebuild") else [1.0] * g["lifetime_years"]
        cum = 0.0
        for t, r in enumerate(ramp[: g["lifetime_years"]]):
            cum += net * r / (1 + g["discount_rate"]) ** (t + 1)
            if cum >= cost:
                payback = t + 1
                break
    return round(cost), round(net), payback


def _knapsack(items: list[tuple[int, float, float]], budget: float, cells: int = 20_000) -> list[int]:
    """0/1 knapsack: indices of items (index, cost, gain) maximising total yearly gain within the budget.
    Costs are rounded UP to a grid of `cells` steps, so the chosen set never exceeds the budget."""
    unit = max(1.0, budget / cells)
    cap = int(budget // unit)
    best = [0.0] * (cap + 1)
    keep: list[bytearray] = []
    for _, cost, gain in items:
        w = math.ceil(cost / unit)
        row = bytearray(cap + 1)
        if w <= cap:
            for c in range(cap, w - 1, -1):
                g = best[c - w] + gain
                if g > best[c]:
                    best[c] = g
                    row[c] = 1
        keep.append(row)
    chosen, c = [], cap
    for k in range(len(items) - 1, -1, -1):
        if keep[k][c]:
            chosen.append(items[k][0])
            c -= math.ceil(items[k][1] / unit)
    return chosen


def budget_plan(dikes: list[dict], budget: float | None) -> dict | None:
    """Best use of the budget: the set of profitable works with the highest total yearly gain that fits in it
    (exact 0/1 knapsack; a greedy "best ratio first" leaves money unused when ratios are similar). Marks inBudget."""
    if not budget:
        for d in dikes:
            d["inBudget"] = None
        return None
    works = [d for d in dikes if d["action"] in WORKS and d.get("costTnd") and (d.get("gainNetTndYear") or 0) > 0]
    # bound the work on very crowded zones: keep the 60 best gain-per-dinar works
    works = sorted(works, key=lambda d: d["gainNetTndYear"] / d["costTnd"], reverse=True)[:60]
    chosen = set(_knapsack([(d["index"], d["costTnd"], d["gainNetTndYear"]) for d in works], budget))
    spent = sum(d["costTnd"] for d in works if d["index"] in chosen)
    gain = sum(d["gainNetTndYear"] for d in works if d["index"] in chosen)
    for d in dikes:
        d["inBudget"] = d["index"] in chosen
    return {"budgetTnd": round(budget), "selected": sorted(chosen), "costTnd": round(spent), "gainTndYear": round(gain),
            "leftTnd": round(budget - spent), "neededTnd": round(sum(d["costTnd"] for d in works))}


def dike_signals(data: Data, detections: list[dict], budget: float | None = None) -> dict:
    ok = data.cfg["decision"]["reliability_ok_pct"]
    dikes = []
    for i, d in enumerate(detections):
        lat, lon, conf = float(d["lat"]), float(d["lon"]), float(d["confidence"])
        length = float(d.get("lengthM") or 0) or None
        flags = []
        if conf < data.high_conf:
            # one decimal: 26.6 % vs 26.6 % would otherwise both print as "27 %"
            pct1 = lambda v: f"{v * 100:.1f} %".replace(".", ",")  # noqa: E731
            flags.append(f"Confiance {pct1(conf)} < {pct1(data.high_conf)} : vérifiez sur l'image que c'est bien une digue.")
        if not data.covered(lat, lon):
            dikes.append({"index": i, "lat": lat, "lon": lon, "confidence": conf, "lengthM": length or 0,
                          "basis": "estimated", "catalogueId": None, "distanceM": None, "condition": "unknown",
                          "yearsOutOf10": None, "yearsOutOf10In2030": None, "runoffP80M3": None, "abandonRiskPct": None,
                          "action": "field_check", "actionReason": ACTION_FR["field_check"], "costTnd": None,
                          "gainNetTndYear": None, "paybackYears": None,
                          "sentence": "Hors de la zone couverte : aucun signal.", "flags": flags + ["Hors zone couverte."]})
            continue

        match = data.near(lat, lon, MATCH_M, k=1)
        if match:
            dist, p = match[0]
            action = p.get("recommended_action") or "field_check"
            cost, net, pb = _num(p.get("cost_estimate_tnd")), _num(p.get("gain_net_p80_tnd")), _num(p.get("payback_year"))
            yrs = _num(p.get("years_out_of_10"))
            sentence = f"Même digue que {p['jessr_id']} du catalogue."
            if yrs is not None:
                sentence += f" Assez d'eau {_years(yrs)}."
            if net is not None and action != "alternative":
                if cost:
                    sentence += f" Travaux ≈ {_fmt(cost)} TND, gain ≈ {_fmt(net)} TND/an"
                    sentence += f", remboursé en {pb:.0f} an{'s' if pb >= 2 else ''}." if pb else "."
                else:
                    sentence += f" Gain de l'entretien ≈ {_fmt(net)} TND/an."
            dikes.append({
                "index": i, "lat": lat, "lon": lon, "confidence": conf, "lengthM": length or _num(p.get("dike_length_m")) or 0,
                "basis": "catalogue", "catalogueId": p["jessr_id"], "distanceM": round(dist),
                "condition": CONDITION.get(p.get("condition"), "unknown"),
                "yearsOutOf10": yrs, "yearsOutOf10In2030": _num(p.get("years_out_of_10_2030")),
                "runoffP80M3": _num(p.get("runoff_p80_m3")), "abandonRiskPct": _num(p.get("abandon_risk_pct")),
                "action": action, "actionReason": ACTION_FR.get(action, ""), "costTnd": cost,
                "gainNetTndYear": net, "paybackYears": pb, "sentence": sentence, "flags": flags,
            })
            continue

        neigh = [p for _, p in data.near(lat, lon, NEIGHBOUR_M, k=NEIGHBOUR_K)]
        flags.append(f"Nouvelle digue : valeurs estimées à partir de {len(neigh)} digue(s) voisine(s), état inconnu."
                     if neigh else "Nouvelle digue sans voisine connue : aucune estimation possible.")
        yrs = _median([_num(p.get("years_out_of_10")) for p in neigh])
        yrs30 = _median([_num(p.get("years_out_of_10_2030")) for p in neigh])
        rel30 = _median([_num(p.get("reliability_2030_pct")) for p in neigh])
        runoff = _median([_num(p.get("runoff_p80_m3")) for p in neigh])
        rain = _median([_num(p.get("rain_mean_mm")) for p in neigh])
        # Same rule as signaux/src/09_decision_export.py for a dike of unknown condition
        action = "field_check" if rel30 is None else ("restore" if rel30 >= ok else "alternative")
        cost, net, pb = _gain_estimate(data.cfg, length or 0, runoff, rain, action) if length else (None, None, None)
        sentence = "Digue absente du catalogue."
        if yrs is not None:
            sentence += f" Ses voisines reçoivent assez d'eau {_years(yrs)}."
        if net is not None:
            sentence += f" Si on la restaure : ≈ {_fmt(cost)} TND de travaux, ≈ {_fmt(net)} TND/an (estimation)."
        dikes.append({
            "index": i, "lat": lat, "lon": lon, "confidence": conf, "lengthM": length or 0,
            "basis": "estimated", "catalogueId": None, "distanceM": None, "condition": "unknown",
            "yearsOutOf10": yrs, "yearsOutOf10In2030": yrs30, "runoffP80M3": runoff,
            "abandonRiskPct": _median([_num(p.get("abandon_risk_pct")) for p in neigh]),
            "action": action, "actionReason": ACTION_FR.get(f"{action}_unknown", ACTION_FR[action]), "costTnd": cost, "gainNetTndYear": net,
            "paybackYears": pb, "sentence": sentence, "flags": flags,
        })

    worth = sum(1 for d in dikes if d["action"] in ("repair_now", "restore", "rebuild"))
    matched = sum(1 for d in dikes if d["basis"] == "catalogue")
    return {"dikes": dikes, "summary": {"total": len(dikes), "matched": matched, "estimated": len(dikes) - matched,
                                        "worthRestoring": worth}, "budget": budget_plan(dikes, budget)}
