"""Mémoire de l'eau: cost model per jessr (shared by step 14, step 11_gain and the app).

Method A "per hectare of terrace" (default, always works). WOCAT Jessour record (IRA Médenine / CRDA, 2008):
    establishment 3,000 TD/ha = labour 120 days + plants 800 + building material 1,000
    maintenance     900 TD/ha/yr = labour 40 days + plants 200 + material 300
  updated to today: labour days × wage (SMAG 2026, 21.336 TD/day), plants and material × inflation factor.
Method B "bill of quantities" (more exact, used when earth, stone and labour unit prices are given):
    dike volume (m³) = length × height × (top width + base width) / 2
    cost = earth m³ × price + stone m³ × price + labour days × wage + machine hours × price + trees × price
  (machinery and tree prices are optional: 0 when not given).
Works per action = share of a new jessr (config finance.share_of_establishment); maintain pays only the
yearly maintenance; "alternative" = one cistern. Every value comes from config.yaml `finance`.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

REQUIRED_B = ("earth_price_tnd_m3", "stone_price_tnd_m3", "labour_days_per_m3")
OPTIONAL_B = ("machinery_hours_per_m3", "machinery_price_tnd_h", "tree_price_tnd")


def cost_per_ha(cfg: dict) -> dict:
    """Method A: establishment and yearly maintenance cost per hectare of terrace, today (TND)."""
    m = cfg["finance"]["method_a"]

    def cost(part):
        return part["labour_days"] * m["wage_tnd_day"] + (part["plants_tnd"] + part["material_tnd"]) * m["inflation_factor"]

    return {"establishment_ha": cost(m["establishment"]), "maintenance_ha_year": cost(m["maintenance_year"])}


def boq_ready(fc: dict) -> bool:
    return all(fc["method_b"].get(k) is not None for k in REQUIRED_B)


def boq_cost(fc: dict, wage: float, length_m, area_ha):
    """Method B: full cost of a new jessr from the bill of quantities (scalars or arrays)."""
    b = fc["method_b"]
    opt = {k: (b.get(k) or 0.0) for k in OPTIONAL_B}
    vol = length_m * b["dike_height_m"] * (b["dike_top_width_m"] + b["dike_base_width_m"]) / 2
    stone, earth = vol * b["stone_share"], vol * (1 - b["stone_share"])
    return (earth * b["earth_price_tnd_m3"] + stone * b["stone_price_tnd_m3"]
            + vol * b["labour_days_per_m3"] * wage
            + vol * opt["machinery_hours_per_m3"] * opt["machinery_price_tnd_h"]
            + area_ha * b["trees_per_ha"] * opt["tree_price_tnd"])


def economics(cfg: dict, sites: pd.DataFrame) -> pd.DataFrame:
    """Cost of the recommended action per jessr.

    sites needs: jessr_id, recommended_action, terrace_area_m2, dike_length_m.
    Returns: jessr_id, cost_method, cost_estimate_tnd, maintenance_tnd_year.
    """
    fc = cfg["finance"]
    uc = cost_per_ha(cfg)
    wage = fc["method_a"]["wage_tnd_day"]
    ha = sites["terrace_area_m2"].to_numpy(float) / 10000
    act = sites["recommended_action"].to_numpy()
    share = np.array([fc["share_of_establishment"].get(a, 0.0) for a in act])
    if boq_ready(fc):
        new = boq_cost(fc, wage, sites["dike_length_m"].to_numpy(float), ha)
        method = "B_bill_of_quantities"
    else:
        new = uc["establishment_ha"] * ha
        method = "A_per_hectare"
    maint = uc["maintenance_ha_year"] * ha
    maint = np.where(act == "maintain", maint * fc["maintain_share_of_maintenance"], maint)
    cist = act == "alternative"
    return pd.DataFrame({
        "jessr_id": sites["jessr_id"].to_numpy(),
        "cost_method": np.where(cist, "cistern", method),
        "cost_estimate_tnd": np.where(cist, fc["cistern_cost_tnd"], share * new),
        "maintenance_tnd_year": np.where(cist, fc["cistern_cost_tnd"] * fc["cistern_upkeep_share_year"], maint),
    })
