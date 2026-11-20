"""Mémoire de l'eau: jessour gain explorer (Streamlit).

Run:  cd signals && .venv/bin/streamlit run app.py
Sidebar inputs override config.yaml for this session only; every change reruns
cost_model.economics() and the gain functions of src/11_gain.py, then refreshes the map and the top 10.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pandas as pd
import pydeck as pdk
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from common import load_config, load_module  # noqa: E402

st.set_page_config(page_title="Mémoire de l'eau: jessour gain", layout="wide")
gain = load_module("11_gain")
COLORS = {"repair_now": [214, 120, 30], "restore": [31, 106, 134], "rebuild": [176, 58, 46],
          "maintain": [62, 122, 47], "alternative": [140, 140, 140]}


@st.cache_data
def base():
    cfg = load_config()
    return cfg, gain.load_inputs(cfg)


cfg0, df0 = base()
g0, f0 = cfg0["gain"], cfg0["finance"]

# ---------------------------------------------------------------- sidebar
st.sidebar.header("Gain assumptions")
oil_price = st.sidebar.slider("Olive oil price (TND/kg)", 6.0, 25.0, float(g0["oil_price_tnd_kg"]), 0.1)
crop_need = st.sidebar.slider("Crop water need (mm/yr)", 200, 800, int(g0["crop_need_mm"]), 10)
depth = st.sidebar.slider("Terrace depth behind the dike (m)", 10, 100, int(g0["terrace_depth_m"]), 1)
wp = st.sidebar.slider("Water productivity (kg olives / m³)", 0.5, 3.0, float(g0["water_productivity_kg_m3"]), 0.1)
st.sidebar.header("Cost unit prices")
wage = st.sidebar.number_input("Wage (TND/day)", 5.0, 100.0, float(f0["method_a"]["wage_tnd_day"]), 0.5)
st.sidebar.caption("Fill earth, stone and labour to switch from Method A (per hectare) to Method B (bill of quantities).")
earth = st.sidebar.number_input("Earth (TND/m³)", 0.0, 500.0, float(f0["method_b"]["earth_price_tnd_m3"] or 0.0), 1.0)
stone = st.sidebar.number_input("Stone (TND/m³)", 0.0, 500.0, float(f0["method_b"]["stone_price_tnd_m3"] or 0.0), 1.0)
labour = st.sidebar.number_input("Labour (days/m³)", 0.0, 10.0, float(f0["method_b"]["labour_days_per_m3"] or 0.0), 0.1)

cfg = copy.deepcopy(cfg0)
cfg["gain"].update(oil_price_tnd_kg=oil_price, crop_need_mm=crop_need, terrace_depth_m=depth,
                   water_productivity_kg_m3=wp)
cfg["finance"]["method_a"]["wage_tnd_day"] = wage
use_b = earth > 0 and stone > 0 and labour > 0
cfg["finance"]["method_b"].update(earth_price_tnd_m3=earth if use_b else None,
                                  stone_price_tnd_m3=stone if use_b else None,
                                  labour_days_per_m3=labour if use_b else None)

out = gain.compute(cfg, df0)
out = out.merge(df0[["jessr_id", "lon", "lat", "confidence"]], on="jessr_id")
top = gain.top10(out)

# ---------------------------------------------------------------- page
st.title("Mémoire de l'eau: what restoring each jessr is worth")
st.caption(f"{len(out):,} jessour detected in Beni Khedache · costs: "
           f"{'Method B (bill of quantities)' if use_b else 'Method A (WOCAT per hectare)'} · forecast to 2030")
c = st.columns(4)
c[0].metric("Top-10 total cost", f"{top['cost_estimate_tnd'].sum():,.0f} TND")
c[1].metric("Top-10 net gain, safe year", f"{top['gain_net_p80_tnd'].sum():,.0f} TND/yr")
c[2].metric("Median payback", f"{pd.Series(out['payback_year']).dropna().median():.0f} yr")
c[3].metric("Limited by terrace size", f"{(out['limit'] == 'terrace').mean():.0%}")

out["color"] = out["recommended_action"].map(COLORS)
out["radius"] = 18 + 60 * out["jessr_id"].isin(top["jessr_id"])
st.pydeck_chart(pdk.Deck(
    map_style=None,
    initial_view_state=pdk.ViewState(latitude=out["lat"].mean(), longitude=out["lon"].mean(), zoom=12.5),
    layers=[pdk.Layer("ScatterplotLayer", out, get_position=["lon", "lat"], get_fill_color="color",
                      get_radius="radius", pickable=True, opacity=0.8)],
    tooltip={"text": "{jessr_id} · {recommended_action}\nnet {gain_net_p80_tnd} TND/yr · NPV {npv_tnd} TND"}))
st.caption("Colour = action: blue restore, orange repair now, red rebuild, green maintain, grey alternative. "
           "Large dots = top 10.")

st.subheader("Top 10: repair now / restore / rebuild, by NPV then cost per m³")
st.dataframe(top[["jessr_id", "recommended_action", "cost_estimate_tnd", "gain_net_p80_tnd", "gain_p10_tnd",
                  "gain_p90_tnd", "npv_tnd", "payback_year", "cost_per_m3_tnd", "max_loan_tnd", "limit"]],
             hide_index=True, width="stretch")

st.subheader("Jessr card")
jid = st.selectbox("Jessr", list(top["jessr_id"]) + sorted(set(out["jessr_id"]) - set(top["jessr_id"])))
r = out.set_index("jessr_id").loc[jid]
st.write(r["gain_sentence"])
k = st.columns(4)
k[0].metric("Cost", f"{r['cost_estimate_tnd']:,.0f} TND")
k[1].metric("Net gain, safe year", f"{r['gain_net_p80_tnd']:,.0f} TND/yr")
k[2].metric("NPV, 20 years", f"{r['npv_tnd']:,.0f} TND")
k[3].metric("Max Enda loan", f"{r['max_loan_tnd']:,.0f} TND")
st.markdown(
    f"**Cost method:** {r['cost_method']} · **Limit:** {r['limit']} "
    f"({'more water than the terrace can use' if r['limit'] == 'terrace' else 'not enough water for the terrace'})  \n"
    f"**Assumptions:** dike {r['dike_length_m']:.0f} m × terrace depth {depth} m = {r['terrace_area_m2']:,.0f} m²; "
    f"need {crop_need} mm → {r['terrace_need_m3']:,.0f} m³; usable water (P80) {r['usable_water_p80_m3']:,.0f} m³; "
    f"{wp} kg olives/m³ × {cfg['gain']['oil_yield']:.0%} oil × {oil_price} TND/kg; harvest cost "
    f"{cfg['gain']['harvest_cost_share']:.0%}; maintenance {r['maintenance_tnd_year']:,.0f} TND/yr; discount rate "
    f"{cfg['gain']['discount_rate']:.0%} over {cfg['gain']['lifetime_years']} years; wage {wage} TND/day.")
