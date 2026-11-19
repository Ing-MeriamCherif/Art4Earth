"""Stage 5: priority score + recoverable water (plan.md, stage 5).

Usage:  ../.venv/bin/python pipeline/score.py [outputs/jessour_context.geojson]
Writes  outputs/jessour_scored.geojson   (the single file the app reads)

priority = 0.35 water_potential + 0.25 condition_need + 0.20 downstream_impact
         + 0.10 heritage_value  + 0.10 access                       (0-100)

volume (m3/year) = effective_catchment (m2) x rainfall (m) x runoff coefficient
  - runoff coefficient 0.2 (range 0.1-0.3), an assumption stated in the app
  - effective catchment = 20 ha x (1 - exp(-catchment / 20 ha)): a single dike only retains the
    runoff of its own impluvium; beyond ~20 ha the flood overtops it and feeds the next jessr
    downstream (soft saturation, so a larger catchment still counts a little more)
recoverable_m3 = volume for degrading / abandoned jessour (water lost today), 0 for working ones
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
W = {"water_potential": 0.35, "condition_need": 0.25, "downstream_impact": 0.20,
     "heritage_value": 0.10, "access": 0.10}
RUNOFF, RUNOFF_LO, RUNOFF_HI = 0.2, 0.1, 0.3
CATCH_CAP_M2 = 200_000
NEED = {"degrading": 1.0, "abandoned": 0.6, "unknown": 0.4, "working": 0.2}
LABELS = {"water_potential": "high water potential", "condition_need": "condition (cheap to save)",
          "downstream_impact": "close to villages / farmland", "heritage_value": "near heritage sites",
          "access": "easy access by road"}


def decay(d, scale):
    return 0.0 if d is None else math.exp(-d / scale)


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT / "jessour_context.geojson"
    gj = json.loads(src.read_text())
    feats = gj["features"]
    P = [f["properties"] for f in feats]

    for p in P:
        catch = p["catchment_m2"] or 0
        p["catchment_eff_m2"] = round(CATCH_CAP_M2 * (1 - math.exp(-catch / CATCH_CAP_M2)))
        rain_m = p["rain_mm"] / 1000
        p["volume_m3"] = round(p["catchment_eff_m2"] * rain_m * RUNOFF)
        p["volume_m3_range"] = [round(p["catchment_eff_m2"] * rain_m * RUNOFF_LO),
                                round(p["catchment_eff_m2"] * rain_m * RUNOFF_HI)]
        p["recoverable_m3"] = 0 if p["condition"] == "working" else p["volume_m3"]

    vmax = np.percentile([p["volume_m3"] for p in P], 95) or 1
    for p in P:
        f = {"water_potential": min(p["volume_m3"] / vmax, 1.0),
             "condition_need": NEED.get(p["condition"], 0.4),
             "downstream_impact": 0.5 * decay(p["dist_village_m"], 1500) + 0.3 * decay(p["dist_farmland_m"], 1000)
                                  + 0.2 * decay(p["dist_dam_m"], 3000),
             # every jessr is heritage in itself; being near a listed site adds to it
             "heritage_value": 0.5 + 0.5 * decay(p["dist_heritage_m"], 2000),
             "access": decay(p["dist_road_m"], 500)}
        p["factors"] = {k: round(v, 3) for k, v in f.items()}
        p["priority"] = round(100 * sum(W[k] * v for k, v in f.items()), 1)
        top = sorted(f, key=lambda k: -W[k] * f[k])[:2]
        p["why"] = " + ".join(LABELS[k] for k in top)

    feats.sort(key=lambda f: -f["properties"]["priority"])
    for rank, f in enumerate(feats, 1):
        f["properties"]["rank"] = rank
    total = sum(p["recoverable_m3"] for p in P)
    gj.setdefault("metadata", {})["score"] = {
        "weights": W, "runoff": RUNOFF, "runoff_range": [RUNOFF_LO, RUNOFF_HI], "catchment_cap_m2": CATCH_CAP_M2,
        "total_volume_m3": sum(p["volume_m3"] for p in P), "total_recoverable_m3": total,
        "counts": {c: sum(p["condition"] == c for p in P) for c in NEED}}
    (OUT / "jessour_scored.geojson").write_text(json.dumps(gj))

    print(f"{len(P)} jessour | recoverable {total:,} m3/year "
          f"(range {sum(p['volume_m3_range'][0] for p in P if p['recoverable_m3']):,}-"
          f"{sum(p['volume_m3_range'][1] for p in P if p['recoverable_m3']):,})")
    print("Top 10:")
    for f in feats[:10]:
        p = f["properties"]
        print(f"  #{p['rank']:2d} {p['id']} {p['priority']:5.1f} {p['condition']:9s} "
              f"{p['volume_m3']:6,} m3/yr  {p['lat']:.5f},{p['lon']:.5f}  {p['why']}")
    print("-> outputs/jessour_scored.geojson")


if __name__ == "__main__":
    main()
