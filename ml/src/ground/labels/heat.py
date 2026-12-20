"""Heat labels from observed (ERA5-Land) wet-bulb temperature (D-016, D-028). Labels only.

A cell-window is a heat event when its observed daily maximum wet-bulb temperature reaches the
danger level. The level is either a fixed value agreed with local experts (`danger_wetbulb_c`) or,
until one is agreed, a percentile of the training season's observed maxima
(`danger_wetbulb_percentile`), computed on training windows only so development and hold-out
never shape it. A window with any unobserved hour stays unknown: a partial maximum could fall
under the level and look like a safe day.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd


def danger_level(train_twb_max: pd.Series, fixed_c: Optional[float], percentile: Optional[float]) -> float:
    """The wet-bulb danger level in °C: the fixed value if set, else the training percentile."""
    if fixed_c is not None:
        return float(fixed_c)
    if percentile is None:
        raise ValueError("set heat.danger_wetbulb_c or heat.danger_wetbulb_percentile")
    if not 50 <= float(percentile) < 100:
        raise ValueError("heat.danger_wetbulb_percentile must be in [50, 100)")
    vals = pd.to_numeric(train_twb_max, errors="coerce").dropna()
    if vals.empty:
        raise ValueError("no observed wet-bulb maxima in the training season")
    return float(np.round(np.percentile(vals, float(percentile)), 2))


def heat_labels(windows: pd.DataFrame, level_c: float) -> pd.DataFrame:
    """windows: cell_id, window_start, split, obs_twb_max. Adds label (1, 0 or NaN) and the level used."""
    out = windows.copy()
    twb = pd.to_numeric(out.obs_twb_max, errors="coerce")
    out["label"] = np.where(twb.isna(), np.nan, (twb >= level_c).astype(float))
    out["danger_wetbulb_c"] = level_c
    return out
