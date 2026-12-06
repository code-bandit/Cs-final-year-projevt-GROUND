"""Model-ready table (§7): one row per cell-window with every feature group, and its feature_spec.json.

The spec below is the single list of model inputs: their order, unit, source, spatial operation, time
window, missing-value rule, static or dynamic, and monotonic direction for each hazard (§8; Chapter 3.4:
risk can only rise with rain or wet-bulb temperature and only fall as HAND rises). Models read the
columns in this order and nothing else, so an audit or key column can never become an input by accident.

Labels are not part of the table yet: they join later on (cell_id, issue_time).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

KEYS = ["cell_id", "issue_time", "window_start", "window_end", "split", "cv_block"]
AUDIT = ["max_available_at", "fc_max_lead_offset_days", "feature_version", "grid_version", "dem_product",
         "osm_snapshot", "ante_product"]

WINDOW = "[T, T+24h)"
STATIC = "static"


@dataclass(frozen=True)
class Feature:
    name: str
    group: str               # wx, ante, phy, built, miss
    unit: str
    source: str
    spatial_op: str
    time_window: str
    missing_rule: str
    kind: str                # static | dynamic
    monotone: Dict[str, int] = field(default_factory=lambda: {"flood": 0, "heat": 0})


def _m(flood: int = 0, heat: int = 0) -> Dict[str, int]:
    return {"flood": flood, "heat": heat}


FC = "Open-Meteo Previous Runs (ecmwf_ifs025, gfs_seamless, icon_seamless), D-004"
FC_OP = "model grid value at the cell centroid; mean over models"
FC_MISS = "NaN if no model has a usable hour; partial windows flagged by the miss_ column"
ANTE = "GPM IMERG Early V07 (D-011, D-014)"
ANTE_WIN = "[T - 4h - {h}h, T - 4h)"
ANTE_MISS = "NaN until IMERG is downloaded; gaps flagged by miss_ante_hours, never filled"
DEM = "FABDEM V1-2 (D-013)"
OSM = "OpenStreetMap via Overpass, dated snapshot (D-015)"

SPEC: List[Feature] = [
    # forecast weather: rain
    Feature("wx_fc_rain_window_sum", "wx", "mm", FC, FC_OP, WINDOW, FC_MISS, "dynamic", _m(1, 0)),
    Feature("wx_fc_rain_window_max_1h", "wx", "mm/h", FC, FC_OP + " of the wettest hour", WINDOW, FC_MISS, "dynamic", _m(1, 0)),
    Feature("wx_fc_model_spread", "wx", "mm", FC, "std over models of the window total", WINDOW, "NaN with fewer than two models", "dynamic"),
    # forecast weather: heat (D-016)
    Feature("wx_fc_tmax_window", "wx", "°C", FC, FC_OP + " of the hottest hour", WINDOW, FC_MISS, "dynamic", _m(0, 1)),
    Feature("wx_fc_twb_max_window", "wx", "°C", FC + "; wet-bulb by Stull (2011)", FC_OP + " of the highest hourly wet-bulb", WINDOW, FC_MISS, "dynamic", _m(0, 1)),
    Feature("wx_fc_twb_mean_window", "wx", "°C", FC + "; wet-bulb by Stull (2011)", FC_OP + " of the mean hourly wet-bulb", WINDOW, FC_MISS, "dynamic", _m(0, 1)),
    Feature("wx_fc_rh_mean_window", "wx", "%", FC, FC_OP + " of mean relative humidity", WINDOW, FC_MISS, "dynamic"),
    Feature("wx_fc_twb_model_spread", "wx", "°C", FC, "std over models of the wet-bulb maximum", WINDOW, "NaN with fewer than two models", "dynamic"),
    # observed antecedent rain
    Feature("ante_rain_6h", "ante", "mm", ANTE, "IMERG pixel containing the cell centroid", ANTE_WIN.format(h=6), ANTE_MISS, "dynamic", _m(1, 0)),
    Feature("ante_rain_24h", "ante", "mm", ANTE, "IMERG pixel containing the cell centroid", ANTE_WIN.format(h=24), ANTE_MISS, "dynamic", _m(1, 0)),
    Feature("ante_rain_72h", "ante", "mm", ANTE, "IMERG pixel containing the cell centroid", ANTE_WIN.format(h=72), ANTE_MISS, "dynamic", _m(1, 0)),
    # terrain
    Feature("phy_elev_mean", "phy", "m", DEM, "mean of 30 m pixels in the cell", STATIC, "none (all cells covered)", STATIC),
    Feature("phy_hand_p10", "phy", "m", DEM, "10th percentile of pixel HAND in the cell", STATIC, "none", STATIC, _m(-1, 0)),
    Feature("phy_hand_median", "phy", "m", DEM, "median of pixel HAND in the cell", STATIC, "none", STATIC),
    Feature("phy_low_hand_frac", "phy", "fraction", DEM, "share of pixels with HAND <= 1 m", STATIC, "none", STATIC, _m(1, 0)),
    Feature("phy_twi_mean", "phy", "index", DEM, "mean topographic wetness index", STATIC, "none", STATIC),
    Feature("phy_slope_mean", "phy", "degrees", DEM, "mean pixel slope", STATIC, "none", STATIC, _m(-1, 0)),
    Feature("phy_water_frac", "phy", "fraction", DEM, "share of pixels at or below 0 m", STATIC, "none", STATIC),
    # built environment
    Feature("built_impervious_frac", "built", "fraction", OSM, "union of buildings, road surfaces and parking, clipped to the cell", STATIC, "none", STATIC, _m(1, 0)),
    Feature("built_building_frac", "built", "fraction", OSM, "building footprint area / cell area", STATIC, "none", STATIC),
    Feature("built_building_per_km2", "built", "1/km²", OSM, "buildings with centroid in the cell / cell area", STATIC, "none", STATIC),
    Feature("built_road_km_per_km2", "built", "km/km²", OSM, "drivable road length clipped to the cell / cell area", STATIC, "none", STATIC),
    Feature("built_drain_km_per_km2", "built", "km/km²", OSM, "mapped drain, ditch and canal length / cell area", STATIC, "none (sparse mapping: 0 means none mapped)", STATIC),
    # missingness (computed without looking ahead)
    Feature("miss_fc_hours", "miss", "hours", FC, "worst model", WINDOW, "24 when no forecast at all", "dynamic"),
    Feature("miss_heat_hours", "miss", "hours", FC, "worst model; an hour needs temperature and humidity", WINDOW, "24 when no forecast at all", "dynamic"),
    Feature("miss_ante_hours", "miss", "hours", ANTE, "hours of the 72 h window with no observation", ANTE_WIN.format(h=72), "72 when IMERG is absent", "dynamic"),
    Feature("src_age_hours", "miss", "hours", "all dynamic inputs", "issue_time - latest available_at", "at T", "NaN when no dynamic input", "dynamic"),
]
FEATURES = [f.name for f in SPEC]


def spec_json(feature_version: str) -> str:
    body = {
        "feature_version": feature_version,
        "order": FEATURES,
        "features": [{"order": i, **asdict(f)} for i, f in enumerate(SPEC)],
        "monotone_constraints": {hz: [f.monotone[hz] for f in SPEC] for hz in ("flood", "heat")},
    }
    return json.dumps(body, indent=2, ensure_ascii=False) + "\n"


def build(features: pd.DataFrame, cells: pd.DataFrame, terrain: pd.DataFrame, built: pd.DataFrame,
          ante: Optional[pd.DataFrame] = None, ante_product: Optional[str] = None) -> pd.DataFrame:
    """Join the groups on cell_id (static) and (cell_id, issue_time) (dynamic). Every cell-window of
    `features` is kept; a static group missing a cell is an error, not a silent NaN."""
    df = features.merge(cells[["cell_id", "cv_block", "grid_version"]], on="cell_id", how="left", validate="many_to_one")
    for name, static in (("terrain", terrain), ("built", built)):
        missing = set(features.cell_id) - set(static.cell_id)
        if missing:
            raise ValueError(f"{name} has no row for {len(missing)} cells")
        df = df.merge(static, on="cell_id", how="left", validate="many_to_one")

    ante_cols = ["ante_rain_6h", "ante_rain_24h", "ante_rain_72h", "miss_ante_hours"]
    if ante is not None and len(ante):
        a = ante[["cell_id", "issue_time", *ante_cols, "max_available_at"]].rename(
            columns={"max_available_at": "ante_max_available_at"})
        df = df.merge(a, on=["cell_id", "issue_time"], how="left", validate="one_to_one")
        df["max_available_at"] = df[["max_available_at", "ante_max_available_at"]].max(axis=1)
        df = df.drop(columns="ante_max_available_at")
        df["miss_ante_hours"] = df["miss_ante_hours"].fillna(72)
    else:
        for c in ante_cols:
            df[c] = 72.0 if c == "miss_ante_hours" else np.nan
    df["ante_product"] = ante_product
    df["src_age_hours"] = (df.issue_time - df.max_available_at) / pd.Timedelta(hours=1)
    for c in AUDIT:
        if c not in df:
            df[c] = None
    return df[KEYS + FEATURES + AUDIT].sort_values(["issue_time", "cell_id"]).reset_index(drop=True)


def summary(df: pd.DataFrame) -> pd.DataFrame:
    """Per feature: missing share and range, in spec order."""
    rows = []
    for f in SPEC:
        s = df[f.name]
        rows.append({"feature": f.name, "group": f.group, "unit": f.unit, "missing": s.isna().mean(),
                     "min": s.min(), "median": s.median(), "max": s.max()})
    return pd.DataFrame(rows)


def write_spec(path: Path, feature_version: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(spec_json(feature_version), encoding="utf8")
