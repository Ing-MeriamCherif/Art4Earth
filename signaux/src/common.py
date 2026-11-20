"""Shared helpers: config, paths, logging, CRS, QC printer, backend choice."""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent          # signaux/
SRC = ROOT / "src"
RAW = ROOT / "data" / "raw"
INTERIM = ROOT / "data" / "interim"
PROCESSED = ROOT / "data" / "processed"
OUTPUTS = ROOT / "outputs"
CHARTS = OUTPUTS / "charts"
QC = OUTPUTS / "qc"
DECISIONS = ROOT / "DECISIONS.md"

for d in (RAW, INTERIM, PROCESSED, CHARTS, QC):
    d.mkdir(parents=True, exist_ok=True)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                    datefmt="%H:%M:%S")
log = logging.getLogger("signals")


def load_config(path: str | Path | None = None) -> dict:
    path = Path(path) if path else ROOT / "config.yaml"
    with open(path) as f:
        return yaml.safe_load(f)


def vision_conf(cfg: dict, key: str, default: float) -> float:
    """A confidence threshold from the vision team's best_config.json (falls back to default)."""
    try:
        return float(json.loads(resolve(cfg["points"]["vision_config"]).read_text())[key])
    except Exception:  # noqa: BLE001
        return float(default)


def resolve(p: str | Path) -> Path:
    """Paths in config are relative to signaux/."""
    p = Path(p)
    return p if p.is_absolute() else (ROOT / p).resolve()


def metric_crs(cfg: dict) -> str:
    return f"EPSG:{cfg['crs_metric']}"


def bbox_buffered(cfg: dict):
    """bbox + buffer, as a lon/lat tuple (approximate, via UTM)."""
    import geopandas as gpd
    from shapely.geometry import box

    g = gpd.GeoSeries([box(*cfg["bbox"])], crs="EPSG:4326").to_crs(metric_crs(cfg))
    return tuple(g.buffer(cfg["bbox_buffer_m"], join_style=2).to_crs("EPSG:4326").total_bounds)


def load_module(name: str):
    """Import a step module whose file name starts with a digit (e.g. '04_water_model')."""
    spec = importlib.util.spec_from_file_location(f"step_{name}", SRC / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def rain_daily_path() -> Path:
    """Corrected rain if step 3 produced it, else raw CHIRPS."""
    corrected = PROCESSED / "rain_daily_corrected.csv"
    return corrected if corrected.exists() else PROCESSED / "rain_daily.csv"


RAIN_MAP = PROCESSED / "rain_series_map.csv"


def load_rain() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Daily rain stored once per distinct series: (rain[series_id,date,rain_mm], map[jessr_id,series_id]).

    Thousands of jessr share a handful of CHIRPS cells, so a jessr_id x day table would be tens of
    millions of rows. `expand_rain` gives the jessr_id,date,rain_mm view for a few jessr.
    """
    rain = pd.read_csv(rain_daily_path())
    smap = pd.read_csv(RAIN_MAP) if RAIN_MAP.exists() else \
        pd.DataFrame({"jessr_id": rain["series_id"].unique(), "series_id": rain["series_id"].unique()})
    return rain, smap


def expand_rain(rain: pd.DataFrame, smap: pd.DataFrame, jessr_ids) -> pd.DataFrame:
    """jessr_id,date,rain_mm rows for the given jessr (small subsets only)."""
    m = smap[smap["jessr_id"].isin(list(jessr_ids))]
    return m.merge(rain, on="series_id")[["jessr_id", "date", "rain_mm"]]


def hydro_year(dates: pd.Series, start_month: int) -> pd.Series:
    """Hydrological year labelled by its starting calendar year (Sep 1991-Aug 1992 -> 1991)."""
    d = pd.to_datetime(dates)
    return (d.dt.year - (d.dt.month < start_month).astype(int)).astype(int)


def decision(text: str) -> None:
    """Append one line to DECISIONS.md once (idempotent)."""
    line = f"- {text.strip()}"
    existing = DECISIONS.read_text() if DECISIONS.exists() else "# Decisions and assumptions\n\n"
    if line not in existing.splitlines():
        DECISIONS.write_text(existing.rstrip("\n") + "\n" + line + "\n")


def qc_report(step: str, df: pd.DataFrame | None, key_cols: list[str] | None = None,
              extra: list[str] | None = None) -> str:
    """Print and save a QC summary: rows, missing values, min/max of key columns."""
    lines = [f"QC {step}"]
    if df is not None:
        lines.append(f"rows: {len(df)}")
        if "jessr_id" in df.columns:
            lines.append(f"unique jessr_id: {df['jessr_id'].nunique()}")
        cols = [c for c in (key_cols or df.columns) if c in df.columns and c != "geometry"]
        for c in cols:
            s = df[c]
            miss = int(s.isna().sum())
            if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
                lo, hi = (s.min(), s.max()) if s.notna().any() else (np.nan, np.nan)
                lines.append(f"  {c:32s} missing={miss:5d}  min={lo:.4g}  max={hi:.4g}")
            else:
                top = s.astype(str).value_counts().head(5).to_dict()
                lines.append(f"  {c:32s} missing={miss:5d}  top={top}")
    lines += extra or []
    text = "\n".join(lines)
    print(text)
    (QC / f"{step}.txt").write_text(text + "\n")
    return text


# ---------------------------------------------------------------- backend
_EE_OK: bool | None = None


def use_gee(cfg: dict) -> bool:
    """True if the GEE backend is selected and usable."""
    global _EE_OK
    if cfg.get("backend") == "open":
        return False
    if _EE_OK is None:
        try:
            import ee
            ee.Initialize(project=os.environ.get("EE_PROJECT"))
            ee.Number(1).getInfo()
            _EE_OK = True
        except Exception as exc:  # noqa: BLE001
            log.warning("Earth Engine unavailable (%s): using open-data fallback", str(exc)[:120])
            _EE_OK = False
    if cfg.get("backend") == "gee" and not _EE_OK:
        raise RuntimeError("backend: gee requested but Earth Engine did not initialise")
    return _EE_OK


def write_json(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, indent=1, default=str))
