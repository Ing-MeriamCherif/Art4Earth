"""Step 14: cost and gain of each recommended action + the final future layer for the map.

Cost (TND), two methods:
  A "per hectare of terrace" (default, always works). WOCAT Jessour record (IRA Médenine / CRDA, 2008):
      establishment 3,000 TD/ha = labour 120 days + plants 800 + building material 1,000
      maintenance     900 TD/ha/yr = labour 40 days + plants 200 + material 300
    updated to today: labour days × SMAG 2026 (21.336 TD/day), plants and material × inflation factor.
    Works per action = share of a new jessr (rebuild 1.0, restore 0.5, repair_now 0.25); maintain =
    yearly maintenance; every jessr action also pays yearly maintenance after the works.
  B "bill of quantities" (only if every CRDA unit price in config finance.method_b is set):
      dike volume = length × height × (top + base width) / 2
      cost = earth m³ × price + stone m³ × price + labour days × wage + machine hours × price + trees × price
  alternative: one cistern (majel / fesguia) + upkeep.
Gain: water used by the trees = min(P50 or P80 of that year, need) -> olives (kg/m³) -> oil -> dinars,
  × yield recovered by the action (restore 0.5, rebuild 0.9, repair_now 0.5, maintain 0.2).
  Yearly forecast to the horizon (2030), then the horizon odds held over the investment life.
  alternative: water stored in the cistern × trucked-water price.
NPV at the discount rate over `horizon_years` with P50 (expected) and P80 (8 years in 10), B/C, payback.

Every default is in config.yaml (finance); override on the command line:
  python src/14_finance_layer.py --set finance.oil_price_tnd_kg=15 --set finance.method_a.inflation_factor=2.8

Out: outputs/finance.csv, outputs/finance_summary.csv, outputs/jessour_forecast.geojson
"""
from __future__ import annotations

import argparse

import geopandas as gpd
import numpy as np
import pandas as pd

from common import (INTERIM, OUTPUTS, PROCESSED, decision, load_config, load_module, qc_report,
                    vision_conf)


def unit_costs(cfg) -> dict:
    """Method A costs per hectare today (TND)."""
    m = cfg["finance"]["method_a"]
    def cost(part):
        return part["labour_days"] * m["wage_tnd_day"] + (part["plants_tnd"] + part["material_tnd"]) * m["inflation_factor"]
    return {"establishment_ha": cost(m["establishment"]), "maintenance_ha_year": cost(m["maintenance_year"])}


def boq_ready(fc) -> bool:
    b = fc["method_b"]
    return all(b[k] is not None for k in ("earth_price_tnd_m3", "stone_price_tnd_m3", "labour_days_per_m3",
                                          "machinery_hours_per_m3", "machinery_price_tnd_h", "tree_price_tnd"))


def boq_cost(fc, wage, length_m, area_ha) -> float:
    """Method B: full cost of a new jessr from the bill of quantities."""
    b = fc["method_b"]
    vol = length_m * b["dike_height_m"] * (b["dike_top_width_m"] + b["dike_base_width_m"]) / 2
    stone, earth = vol * b["stone_share"], vol * (1 - b["stone_share"])
    return (earth * b["earth_price_tnd_m3"] + stone * b["stone_price_tnd_m3"] + vol * b["labour_days_per_m3"] * wage
            + vol * b["machinery_hours_per_m3"] * b["machinery_price_tnd_h"]
            + area_ha * b["trees_per_ha"] * b["tree_price_tnd"])


def finance(cfg, sites: pd.DataFrame, outlook: pd.DataFrame) -> pd.DataFrame:
    fc = cfg["finance"]
    main = cfg["cmip6"]["main_scenario"]
    y0 = cfg["outlook"]["years"][0]
    years = list(range(y0 + 1, y0 + 1 + fc["horizon_years"]))
    o = outlook[outlook["scenario"] == main]
    p50 = o.pivot(index="jessr_id", columns="year", values="runoff_p50_m3")
    p80 = o.pivot(index="jessr_id", columns="year", values="runoff_p80_m3")
    last = max(p50.columns)
    yrs = [min(y, last) for y in years]                 # beyond the horizon: hold the horizon year
    disc = np.array([(1 + fc["discount_rate"]) ** -(t + 1) for t in range(len(years))])
    uc = unit_costs(cfg)
    use_b = boq_ready(fc)
    wage = fc["method_a"]["wage_tnd_day"]
    tnd_per_m3 = fc["olive_kg_per_m3"] * fc["oil_yield_kg_per_kg"] * fc["oil_price_tnd_kg"]
    prod = fc["productivity"]
    recovered = {"restore": 1 - prod["orange"], "rebuild": 1 - prod["red"],
                 "repair_now": prod["green"] - prod["orange"], "maintain": fc["maintain_avoided_loss"]}
    rows = []
    for r in sites.itertuples():
        a, ha = r.recommended_action, r.terrace_area_m2 / 10000
        v50 = p50.loc[r.jessr_id, yrs].to_numpy() if r.jessr_id in p50.index else np.zeros(len(yrs))
        v80 = p80.loc[r.jessr_id, yrs].to_numpy() if r.jessr_id in p80.index else np.zeros(len(yrs))
        maint = uc["maintenance_ha_year"] * ha
        if a == "alternative":
            capex, method = fc["cistern_cost_tnd"], "cistern"
            g50 = np.minimum(v50, fc["cistern_capacity_m3"]) * fc["water_value_tnd_m3"]
            g80 = np.minimum(v80, fc["cistern_capacity_m3"]) * fc["water_value_tnd_m3"]
            upkeep = np.full(len(yrs), capex * fc["cistern_upkeep_share_year"])
        else:
            share = fc["share_of_establishment"].get(a, 0.0)
            if use_b:
                capex, method = share * boq_cost(fc, wage, r.length_m, ha), "B_bill_of_quantities"
            else:
                capex, method = share * uc["establishment_ha"] * ha, "A_per_hectare"
            upkeep = np.full(len(yrs), maint * (fc["maintain_share_of_maintenance"] if a == "maintain" else 1.0))
            g50 = np.minimum(v50, r.need_m3) * tnd_per_m3 * recovered[a]
            g80 = np.minimum(v80, r.need_m3) * tnd_per_m3 * recovered[a]
        pv_cost = capex + float(upkeep @ disc)
        pv50, pv80 = float(g50 @ disc), float(g80 @ disc)
        cum = np.cumsum(g50 - upkeep) - capex
        rows.append({"jessr_id": r.jessr_id, "recommended_action": a, "cost_method": method,
                     "terrace_ha": round(ha, 3), "cost_tnd": round(capex), "upkeep_tnd_year": round(float(upkeep[0])),
                     "gain_tnd_year_first": round(float(g50[0])), "gain_p80_tnd_year_first": round(float(g80[0])),
                     "npv_tnd": round(pv50 - pv_cost), "npv_p80_tnd": round(pv80 - pv_cost),
                     "benefit_cost_ratio": round(pv50 / pv_cost, 2) if pv_cost > 0 else None,
                     "payback_years": int(np.argmax(cum >= 0)) + 1 if (cum >= 0).any() else None})
    return pd.DataFrame(rows)


def summary(cfg, f: pd.DataFrame, conf: pd.Series) -> pd.DataFrame:
    prec = cfg.get("_precision", 1.0)
    hi = vision_conf(cfg, "conf_precision75", 0.0)
    rows = []
    for name, sub in [("all detections", f), (f"confidence >= {hi:.2f}", f[f["jessr_id"].map(conf) >= hi])]:
        for a, g in list(sub.groupby("recommended_action")) + [("TOTAL", sub)]:
            rows.append({"subset": name, "action": a, "sites": len(g),
                         "cost_tnd": int(g["cost_tnd"].sum()),
                         "upkeep_tnd_year": int(g["upkeep_tnd_year"].sum()),
                         "gain_tnd_year_first": int(g["gain_tnd_year_first"].sum()),
                         "npv_tnd": int(g["npv_tnd"].sum()), "npv_p80_tnd": int(g["npv_p80_tnd"].sum()),
                         "bcr_median": float(g["benefit_cost_ratio"].median()) if g["benefit_cost_ratio"].notna().any() else None,
                         "share_npv_positive_pct": round(100 * float((g["npv_tnd"] > 0).mean()), 1)})
    s = pd.DataFrame(rows)
    # expected real totals: only ~precision of detections are real dikes
    t = s[(s["subset"] == "all detections") & (s["action"] == "TOTAL")].iloc[0]
    s = pd.concat([s, pd.DataFrame([{"subset": f"all, × detection precision {prec:.2f}", "action": "TOTAL",
                                     "sites": round(t["sites"] * prec), "cost_tnd": round(t["cost_tnd"] * prec),
                                     "upkeep_tnd_year": round(t["upkeep_tnd_year"] * prec),
                                     "gain_tnd_year_first": round(t["gain_tnd_year_first"] * prec),
                                     "npv_tnd": round(t["npv_tnd"] * prec)}])], ignore_index=True)
    return s


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="override a config value, e.g. finance.oil_price_tnd_kg=15")
    args = ap.parse_args()
    cfg = load_config(args.config)
    import yaml
    for kv in args.set:
        k, v = kv.split("=", 1)
        node = cfg
        *path, leaf = k.split(".")
        for part in path:
            node = node[part]
        node[leaf] = yaml.safe_load(v)
    pts = gpd.read_file(INTERIM / "jessour_points.geojson")
    cat = gpd.read_file(INTERIM / "catchments.geojson").drop(columns="geometry")
    dec = pd.read_csv(PROCESSED / "decision.csv")
    outlook = pd.read_csv(PROCESSED / "outlook_yearly.csv")
    sites = pd.DataFrame(pts.drop(columns="geometry")).merge(pd.DataFrame(cat), on="jessr_id").merge(
        dec[["jessr_id", "recommended_action"]], on="jessr_id")
    sites["length_m"] = sites["length_m"].fillna(sites["length_m"].median())
    sites["terrace_area_m2"] = sites["terrace_area_m2"].fillna(sites["length_m"] * cfg["need"]["terrace_depth_m"])
    try:
        import json as _j
        from common import resolve
        vc = _j.loads(resolve(cfg["points"]["vision_config"]).read_text())
        cfg["_precision"] = [v for k, v in vc.items() if k.startswith("production_metrics")][0]["box_touches_dike"][0]
    except Exception:  # noqa: BLE001
        cfg["_precision"] = 1.0
    f = finance(cfg, sites, outlook)
    f.to_csv(OUTPUTS / "finance.csv", index=False)
    s = summary(cfg, f, pts.set_index("jessr_id")["confidence"])
    s.to_csv(OUTPUTS / "finance_summary.csv", index=False)
    uc = unit_costs(cfg)
    decision(f"Finance cost Method A (WOCAT Jessour, IRA Médenine 2008, per ha of terrace): establishment "
             f"{uc['establishment_ha']:,.0f} TD/ha and maintenance {uc['maintenance_ha_year']:,.0f} TD/ha/yr today "
             f"(labour at SMAG {cfg['finance']['method_a']['wage_tnd_day']} TD/day, plants and material × "
             f"{cfg['finance']['method_a']['inflation_factor']}); Method B only if CRDA unit prices are given.")
    decision("Finance (step 14): unit costs, yields and prices in config `finance` are planning assumptions "
             "to replace with CRDA / Enda figures; gains follow the yearly water outlook (main scenario) to "
             f"{cfg['horizon']['year']}, then the {cfg['horizon']['year']} odds are held constant over the "
             f"{cfg['finance']['horizon_years']}-year investment life (no forecast beyond {cfg['horizon']['year']}).")

    # ---------------- final future layer
    ol = load_module("12_yearly_outlook")
    ol.export_map(cfg, outlook)                         # yearly water outlook columns
    layer = gpd.read_file(OUTPUTS / "jessour_forecast.geojson")
    if "condition_2030" in layer:
        layer = layer.rename(columns={"condition_2030": "condition_2030_trend"})
    ml = PROCESSED / "ndvi_ml_forecast.csv"
    if ml.exists():
        m = pd.read_csv(ml)
        layer = layer.merge(m[["jessr_id"] + [c for c in m.columns if c.startswith("condition_ml_")]],
                            on="jessr_id", how="left")
    layer = layer.merge(dec[["jessr_id", "recommended_action", "priority_score", "priority_rank",
                             "buildings_1km", "heritage_near"]], on="jessr_id", how="left")
    layer = layer.merge(f.drop(columns=["recommended_action"]), on="jessr_id", how="left")
    layer.to_file(OUTPUTS / "jessour_forecast.geojson", driver="GeoJSON")
    tot = s[(s["subset"] == "all detections") & (s["action"] == "TOTAL")].iloc[0]
    qc_report("14_finance_layer", f, ["cost_tnd", "gain_tnd_year_first", "npv_tnd", "benefit_cost_ratio",
                                      "payback_years"],
              ["per action:\n" + s.to_string(index=False),
               f"forecast layer columns: {len(layer.columns)}, rows: {len(layer)}",
               f"total cost {tot['cost_tnd']:,} TND, first-year gain {tot['gain_tnd_year_first']:,} TND"])


if __name__ == "__main__":
    main()
