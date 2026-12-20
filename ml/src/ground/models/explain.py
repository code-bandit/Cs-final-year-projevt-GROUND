"""Why a warning was issued: SHAP contributions per cell-window (Chapter 3.5; Lundberg and Lee, 2017).

LightGBM: exact TreeSHAP from LightGBM itself (`pred_contrib`), in log-odds; contributions plus the
expected value add up to the model's raw score for every row.

Stack: its log-odds are c0 + c1·logit(p_LightGBM) + c2·logit(p_GNN). Writing logit(p_LightGBM) as
TreeSHAP's base value + feature contributions, and the GNN term as its training-season mean + the
deviation from it, gives an exact additive split of the stack's log-odds into
  - one contribution per feature (c1 × TreeSHAP), and
  - one "neighbouring cells (GNN)" contribution (c2 × deviation of the GNN's log-odds),
plus a constant. The GNN term is not split further: it is what the drainage and road neighbours add.
The split is exact except where a base probability lies within 1e-6 of 0 or 1, where the stack clips
the log-odds (about ±13.8) and the contributions don't.
Calibration is a monotonic transform applied afterwards, so the drivers are ranked on the log-odds
scale (the report says so).
"""
from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from ground.features.table import SPEC

GNN_TERM = "neighbours_gnn"
EPS = 1e-6

# Plain-language templates for the drivers shown to operators (value formatted from the row).
PHRASE: Dict[str, str] = {
    "wx_fc_rain_window_sum": "forecast rain {v:.0f} mm in the next 24 hours",
    "wx_fc_rain_window_max_1h": "forecast downpour of {v:.0f} mm in the wettest hour",
    "wx_fc_model_spread": "weather models disagree by {v:.0f} mm",
    "wx_fc_tmax_window": "forecast maximum temperature {v:.1f} °C",
    "wx_fc_twb_max_window": "forecast wet-bulb temperature up to {v:.1f} °C",
    "wx_fc_twb_mean_window": "forecast mean wet-bulb temperature {v:.1f} °C",
    "wx_fc_rh_mean_window": "forecast humidity {v:.0f}%",
    "ante_rain_6h": "{v:.0f} mm of rain observed in the previous 6 hours",
    "ante_rain_24h": "{v:.0f} mm of rain observed in the previous 24 hours",
    "ante_rain_72h": "{v:.0f} mm of rain observed in the previous 3 days",
    "phy_low_hand_frac": "low-lying ground: {p:.0f}% of the cell within 1 m of drainage",
    "phy_hand_p10": "lowest parts of the cell only {v:.1f} m above drainage",
    "phy_hand_median": "typical height above drainage {v:.1f} m",
    "phy_twi_mean": "wetness index {v:.1f} (water collects here)",
    "phy_slope_mean": "flat ground (mean slope {v:.1f}°)",
    "phy_elev_mean": "mean elevation {v:.1f} m",
    "phy_water_frac": "{p:.0f}% of the cell is lagoon or water",
    "built_impervious_frac": "sealed surfaces: {p:.0f}% of the cell is buildings, roads or paving",
    "built_building_frac": "buildings cover {p:.0f}% of the cell",
    "built_building_per_km2": "{v:.0f} buildings per km²",
    "built_road_km_per_km2": "{v:.0f} km of road per km²",
    "built_drain_km_per_km2": "{v:.1f} km of mapped drains per km²",
    GNN_TERM: "water and traffic from neighbouring cells (drainage and road network)",
}


def phrase(feature: str, value) -> str:
    t = PHRASE.get(feature)
    if t is None:
        return feature.replace("_", " ")
    if "{" not in t:
        return t                                   # a term with no single input value (the GNN term)
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return t.split(":")[0].split("{")[0].strip() + " (no data)"
    return t.format(v=float(value), p=100 * float(value))


def lgbm_contributions(m, df: pd.DataFrame) -> pd.DataFrame:
    """TreeSHAP in log-odds: one column per feature + 'expected_value'. Rows add up to the raw score."""
    X = df[m.features].astype(float)
    c = m.model.booster_.predict(X, pred_contrib=True)
    out = pd.DataFrame(c[:, :-1], columns=m.features, index=df.index)
    out["expected_value"] = c[:, -1]
    return out


def _logit(p):
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    return np.log(p / (1 - p))


def stack_contributions(s, df: pd.DataFrame, gnn_center: Optional[float] = None) -> pd.DataFrame:
    """Exact split of the stack's log-odds (see module doc). `gnn_center` is the GNN's mean log-odds
    on the training season; with None it is taken from df (fine for a report, not for deployment)."""
    meta = s.meta
    coef = dict(zip(meta.bases, meta.coef))
    out = pd.DataFrame(index=df.index)
    const = meta.intercept
    if "lgbm" in coef:
        lc = lgbm_contributions(s.lgbm, df)
        for f in s.lgbm.features:
            out[f] = coef["lgbm"] * lc[f]
        const = const + coef["lgbm"] * lc["expected_value"]
    if "gnn" in coef:
        lg = _logit(s.gnn.predict_proba(df))
        center = float(np.mean(lg)) if gnn_center is None else gnn_center
        out[GNN_TERM] = coef["gnn"] * (lg - center)
        const = const + coef["gnn"] * center
    out["expected_value"] = const
    return out


def top_drivers(contrib: pd.DataFrame, df: pd.DataFrame, k: int = 3, direction: int = 1) -> pd.Series:
    """The k largest contributions pushing towards impact (direction 1) or away from it (-1), as
    plain-language text, one string per row."""
    feats = [c for c in contrib.columns if c != "expected_value"]
    out = []
    for i in contrib.index:
        row = contrib.loc[i, feats] * direction
        top = row[row > 0].sort_values(ascending=False).head(k)
        parts = [f"{phrase(f, df.loc[i, f] if f in df else None)} (+{v:.2f})" for f, v in top.items()]
        out.append("; ".join(parts) if parts else "no single factor stands out")
    return pd.Series(out, index=contrib.index)


def global_importance(contrib: pd.DataFrame) -> pd.DataFrame:
    """Mean absolute contribution per feature (the SHAP summary ranking), with the spec group."""
    group = {f.name: f.group for f in SPEC}
    feats = [c for c in contrib.columns if c != "expected_value"]
    imp = contrib[feats].abs().mean().sort_values(ascending=False)
    return pd.DataFrame({"feature": imp.index, "group": [group.get(f, "gnn") for f in imp.index],
                         "mean_abs_log_odds": imp.to_numpy()})


def driver_lists(contrib: pd.DataFrame, df: pd.DataFrame, k: int = 3) -> pd.Series:
    """Structured drivers per row for the run file: [{feature, text, contribution}], strongest first,
    only factors pushing towards impact."""
    feats = [c for c in contrib.columns if c != "expected_value"]
    out = []
    for i in contrib.index:
        row = contrib.loc[i, feats]
        top = row[row > 0].sort_values(ascending=False).head(k)
        out.append([{"feature": f, "text": phrase(f, df.loc[i, f] if f in df else None),
                     "contribution": round(float(v), 3)} for f, v in top.items()])
    return pd.Series(out, index=contrib.index)
