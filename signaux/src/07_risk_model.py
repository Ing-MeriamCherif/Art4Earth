"""Step 7: abandonment-risk model (Random Forest + spatial CV + SHAP).

Label: red = 1, green = 0 (orange excluded from training, predicted afterwards).
Features: terrain, catchment, rain trend, water reliability, access. Never NDVI-derived.
Spatial CV: GroupKFold by tile_id (1 km grid cell if tile_id missing).
Out: data/processed/risk.csv (jessr_id, abandon_risk_pct), outputs/charts/shap_importance.png
"""
from __future__ import annotations

import argparse

import geopandas as gpd
import numpy as np
import pandas as pd

from common import CHARTS, INTERIM, PROCESSED, decision, load_config, log, metric_crs, qc_report

PLAIN = {"slope_mean_deg": "catchment slope", "catchment_area_m2": "catchment size",
         "elevation_m": "elevation", "rain_trend_mm_decade": "rainfall trend",
         "reliability_pct": "water reliability", "dist_village_m": "distance to the nearest village",
         "dist_road_m": "distance to the nearest road"}


def load_table(cfg) -> pd.DataFrame:
    pts = gpd.read_file(INTERIM / "jessour_points.geojson")
    cat = gpd.read_file(INTERIM / "catchments.geojson").drop(columns=["geometry", "need_m3"], errors="ignore")
    df = pd.DataFrame(pts.drop(columns="geometry")).merge(cat, on="jessr_id", how="left")
    for f in (INTERIM / "context.csv", PROCESSED / "trends.csv", PROCESSED / "forecast_water.csv",
              PROCESSED / "ndvi_signals.csv"):
        if f.exists():
            df = df.merge(pd.read_csv(f), on="jessr_id", how="left")
    # spatial groups: tile_id, or a 1 km grid cell
    pm = pts.to_crs(metric_crs(cfg))
    g = cfg["risk"]["grid_m"]
    cell = ((pm.geometry.x // g).astype(int).astype(str) + "_" + (pm.geometry.y // g).astype(int).astype(str))
    df["cv_group"] = df["tile_id"].where(df["tile_id"].notna(), "g" + cell.values)
    return df


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config")
    args = ap.parse_args()
    cfg = load_config(args.config)
    rc = cfg["risk"]
    df = load_table(cfg)
    feats = [f for f in rc["features"] if f in df]
    out = pd.DataFrame({"jessr_id": df["jessr_id"], "abandon_risk_pct": np.nan})
    cond = df.get("condition", pd.Series(index=df.index, dtype=object))
    lab = df[cond.isin(["red", "green"])].copy()
    lab["y"] = (lab["condition"] == "red").astype(int)
    n1, n0 = int(lab["y"].sum()), int((lab["y"] == 0).sum())
    extra = [f"labelled: red={n1}, green={n0}, orange/unknown={len(df) - len(lab)}",
             f"features: {feats}"]

    if min(n1, n0) < rc["min_per_class"] or len(feats) == 0:
        msg = (f"Risk model skipped: {n1} red / {n0} green labelled jessr (< {rc['min_per_class']} in a "
               f"class); abandon_risk_pct = NaN.")
        decision(msg)
        log.warning(msg)
        extra.append(msg)
        out.to_csv(PROCESSED / "risk.csv", index=False)
        qc_report("07_risk_model", out, ["abandon_risk_pct"], extra)
        return

    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import GroupKFold

    X = lab[feats].fillna(lab[feats].median())
    y = lab["y"].to_numpy()
    groups = lab["cv_group"].to_numpy()
    n_splits = min(rc["n_folds"], len(np.unique(groups)))
    aucs = []
    for tr, te in GroupKFold(n_splits).split(X, y, groups):
        if len(np.unique(y[te])) < 2 or len(np.unique(y[tr])) < 2:
            continue
        m = RandomForestClassifier(n_estimators=rc["n_estimators"], class_weight="balanced",
                                   random_state=cfg["seed"], n_jobs=-1).fit(X.iloc[tr], y[tr])
        aucs.append(roc_auc_score(y[te], m.predict_proba(X.iloc[te])[:, 1]))
    auc_txt = (f"spatial CV ROC-AUC = {np.mean(aucs):.2f} ± {np.std(aucs):.2f} ({len(aucs)} folds)"
               if aucs else "spatial CV ROC-AUC: no fold had both classes")
    model = RandomForestClassifier(n_estimators=rc["n_estimators"], class_weight="balanced",
                                   random_state=cfg["seed"], n_jobs=-1).fit(X, y)
    Xall = df[feats].fillna(lab[feats].median())
    out["abandon_risk_pct"] = (100 * model.predict_proba(Xall)[:, 1]).round(1)

    # SHAP
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import shap
    sv = shap.TreeExplainer(model).shap_values(X)
    sv1 = sv[1] if isinstance(sv, list) else (sv[..., 1] if np.ndim(sv) == 3 else sv)
    imp = pd.Series(np.abs(sv1).mean(0), index=feats).sort_values()
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.barh([PLAIN.get(f, f) for f in imp.index], imp.values, color="#3b6ea5")
    ax.set_xlabel("mean |SHAP value| (impact on abandonment risk)")
    ax.set_title("What drives abandonment risk")
    fig.tight_layout()
    fig.savefig(CHARTS / "shap_importance.png", dpi=150)
    plt.close(fig)
    top = imp.sort_values(ascending=False).index[:3]
    direction = []
    for f in top:
        corr = np.corrcoef(X[f], sv1[:, feats.index(f)])[0, 1] if X[f].std() > 0 else 0
        direction.append(f"{PLAIN.get(f, f)} ({'higher' if corr > 0 else 'lower'} -> more risk)")
    top_txt = "top 3 drivers: " + "; ".join(direction)
    print(auc_txt)
    print(top_txt)
    (PROCESSED / "risk_summary.txt").write_text(auc_txt + "\n" + top_txt + "\n")
    out.to_csv(PROCESSED / "risk.csv", index=False)
    qc_report("07_risk_model", out, ["abandon_risk_pct"], extra + [auc_txt, top_txt])


if __name__ == "__main__":
    main()
