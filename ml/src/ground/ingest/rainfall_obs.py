"""Observed rainfall (GPM IMERG) timing rules (§5.2).

Features use the Early (or Late) run with its latency added to available_at. The Final run is
gauge-corrected and published months later, so it is used for labels only.

Antecedent windows end at T - latency, not at T, so every window is complete at issue time
instead of always missing its last few hours (D-011). Example: Early run, T = 12:00 UTC,
ante_rain_6h = rain observed in [02:00, 08:00).

Input frames have columns: cell_id, obs_start, obs_end (UTC), rain_mm, product.
Downloading and assigning IMERG to cells: ingest/imerg.py (D-014).
"""
from __future__ import annotations

from typing import Dict, Sequence

import pandas as pd

FEATURE_LATENCY_HOURS: Dict[str, float] = {"imerg-early": 4.0, "imerg-late": 14.0}
LABEL_PRODUCTS = {"imerg-final", "imerg-late", "imerg-early"}


def feature_latency(product: str) -> pd.Timedelta:
    if product not in FEATURE_LATENCY_HOURS:
        raise ValueError(f"{product!r} can't be a feature; use one of {sorted(FEATURE_LATENCY_HOURS)} (§5.2)")
    return pd.Timedelta(hours=FEATURE_LATENCY_HOURS[product])


def antecedent_features(
    obs: pd.DataFrame, issue_time: pd.Timestamp, product: str, hours: Sequence[int] = (6, 24, 72)
) -> pd.DataFrame:
    """ante_rain_<h>h per cell, plus max_available_at and miss_ante_hours (hours of the longest window
    with no observation)."""
    lat = feature_latency(product)
    cutoff = issue_time - lat
    o = obs[(obs["product"] == product) & (obs.obs_end <= cutoff)]
    longest = max(hours)
    o = o[o.obs_start >= cutoff - pd.Timedelta(hours=longest)]

    out = pd.DataFrame(index=pd.Index(sorted(obs.cell_id.unique()), name="cell_id"))
    for h in hours:
        sel = o[o.obs_start >= cutoff - pd.Timedelta(hours=h)]
        out[f"ante_rain_{h}h"] = sel.groupby("cell_id").rain_mm.sum(min_count=1)

    covered = (o.obs_end - o.obs_start).dt.total_seconds().groupby(o.cell_id).sum() / 3600
    out["miss_ante_hours"] = (longest - covered.reindex(out.index).fillna(0)).clip(lower=0)
    out["max_available_at"] = (o.groupby("cell_id").obs_end.max() + lat).reindex(out.index)
    return out.reset_index()


def window_rain_for_labels(
    obs: pd.DataFrame, window_start: pd.Timestamp, window_end: pd.Timestamp, product: str = "imerg-final"
) -> pd.Series:
    """Observed rain in [window_start, window_end) per cell, for labelling only (no timing limit).

    A cell gets NaN, never a partial sum, unless the window is fully observed: a partial sum could
    fall under the dry-window threshold and create a false negative label."""
    if product not in LABEL_PRODUCTS:
        raise ValueError(f"unknown rainfall product {product!r}")
    o = obs[(obs["product"] == product) & (obs.obs_start >= window_start) & (obs.obs_end <= window_end)]
    o = o[o.rain_mm.notna()]
    total = o.groupby("cell_id").rain_mm.sum()
    covered = (o.obs_end - o.obs_start).groupby(o.cell_id).sum()
    complete = covered[covered >= (window_end - window_start)].index
    return total.where(total.index.isin(complete)).reindex(sorted(obs.cell_id.unique()))
