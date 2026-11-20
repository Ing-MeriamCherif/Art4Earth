"""Acceptance checks on the final outputs (PASS/FAIL) + the end-of-run summary."""
from __future__ import annotations

import argparse
import sys

import geopandas as gpd
import pandas as pd

from common import DECISIONS, INTERIM, OUTPUTS, PROCESSED, QC, load_config, load_module


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config")
    args = ap.parse_args()
    load_config(args.config)
    contract = load_module("09_decision_export").CONTRACT
    path = OUTPUTS / "jessour_scored.geojson"
    checks = []

    def check(name, ok, info=""):
        checks.append((name, bool(ok)))
        print(f"[{'PASS' if ok else 'FAIL'}] {name} {info}")

    g = gpd.read_file(path)
    check("loads with geopandas", len(g) > 0, f"({len(g)} rows)")
    check("CRS EPSG:4326", g.crs is not None and g.crs.to_epsg() == 4326, str(g.crs))
    check("one row per jessr_id", g["jessr_id"].is_unique)
    missing = [c for c in contract if c not in g.columns]
    check("all contract columns present", not missing, f"missing={missing}")
    check("geometry = Point", (g.geom_type == "Point").all())
    vol = [c for c in g.columns if c.endswith("_m3")]
    check("no negative volumes", all((g[c].dropna() >= 0).all() for c in vol))
    check("runoff_p80_m3 <= runoff_p50_m3", (g["runoff_p80_m3"] <= g["runoff_p50_m3"]).all())
    rel = [c for c in g.columns if "reliability" in c and c.endswith("_pct")]
    check("reliability in [0, 100]", all(g[c].dropna().between(0, 100).all() for c in rel))
    fw = pd.read_csv(PROCESSED / "forecast_water.csv")
    share = ((fw["reliability_pct"] - fw["reliability_empirical_pct"]).abs() < 15).mean()
    check("fitted vs empirical reliability < 15 pts for most jessr", share > 0.5, f"({share:.1%})")
    check("no null recommended_action", g["recommended_action"].notna().all())
    fp = OUTPUTS / "jessour_forecast.geojson"
    if fp.exists():
        f = gpd.read_file(fp)
        yc = [c for c in f.columns if c.startswith("years_out_of_10_")]
        check("forecast layer: one row per jessr, EPSG:4326", len(f) == len(g) and f.crs.to_epsg() == 4326,
              f"({len(yc)} years-out-of-10 columns)")
        check("forecast years out of 10 in [0, 10]", all(f[c].dropna().between(0, 10).all() for c in yc))
    else:
        check("forecast layer exists", False, str(fp))
    raw = path.read_text()
    check("no empty strings in properties", '": ""' not in raw)

    # ------------------------------------------------ summary
    cat = gpd.read_file(INTERIM / "catchments.geojson")
    print("\n===== SUMMARY =====")
    print(f"jessour processed: {len(g)}  (sources: {g['source'].value_counts().to_dict()})")
    print(f"catchment fallbacks (buffer): {(cat['catchment_method'] == 'buffer').mean():.1%}")
    vs = PROCESSED / "rain_validation_sentence.txt"
    print("CHIRPS validation:", vs.read_text().strip() if vs.exists() else
          (QC / "03_validate_rain.txt").read_text().splitlines()[1] if (QC / "03_validate_rain.txt").exists()
          else "not run")
    rs = PROCESSED / "risk_summary.txt"
    print("risk model:", rs.read_text().strip().replace("\n", " | ") if rs.exists() else
          "skipped (see DECISIONS.md)")
    print("recommended_action:", g["recommended_action"].value_counts().to_dict())
    hero = pd.read_json(OUTPUTS / "hero.json", typ="series")
    print(f"hero {hero['jessr_id']}: {hero['pitch_sentence']}")
    print("\nAssumptions (DECISIONS.md):")
    print(DECISIONS.read_text())
    n_fail = sum(not ok for _, ok in checks)
    (QC / "acceptance.txt").write_text("\n".join(f"{'PASS' if ok else 'FAIL'} {n}" for n, ok in checks) + "\n")
    print(f"{len(checks) - n_fail}/{len(checks)} checks passed")
    sys.exit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
