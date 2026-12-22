"""Two-week outlook (D-033): a flood and heat level for every cell and each of the next 14 days.

Each evening the job takes the latest live forecast (Open-Meteo forecast API: the same three named
models as training, up to 16 days ahead) and, for each of the next 14 prediction windows, builds the
model's features exactly as the daily job does, then applies the trained model, calibration and
conformal sets. The level of a window is recomputed every evening, so it can go up or down as the
forecast changes; the last value before the window starts (lead 1, issued the evening before) is the
final one.

What differs from the trained setting, and is said wherever the outlook is shown:
  - Lead time. The models were trained and validated on forecasts issued at most ~2 days ahead
    (Previous Runs day 1-2, D-004). Forecasts further ahead are smoother and less skilful, so levels
    for later days are less reliable and tend to be lower. Each day carries a confidence label by lead.
    Lead 1 is the validated setting; leads 2-14 are not validated.
  - Antecedent rain. For a future window the 72 hours before it are partly in the future, so observed
    IMERG Early rain is used up to its latest observation and the forecast (mean over models) after it.
  - Source age. `src_age_hours` describes data staleness under the training rule; the outlook sets it
    to the training median, and expresses staleness through lead time instead.
  - Models. A model is used for a window only if it covers all 24 hours (ICON ends after ~7.5 days);
    a window no model covers fully is `unknown`, never `none`.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

LIVE_URL = "https://api.open-meteo.com/v1/forecast"
LEVELS = ["unknown", "none", "watch", "yellow", "amber", "red"]


def live_params(lats: Sequence[float], lons: Sequence[float], variables: Sequence[str], models: Sequence[str],
                forecast_days: int = 16, past_days: int = 3) -> Dict[str, str]:
    return {
        "latitude": ",".join(f"{x:.5f}" for x in lats),
        "longitude": ",".join(f"{x:.5f}" for x in lons),
        "hourly": ",".join(variables),
        "models": ",".join(models),
        "forecast_days": str(forecast_days),
        "past_days": str(past_days),
        "timezone": "GMT",
    }


def parse_live(payload, cell_ids: Sequence[str], variables: Sequence[str], models: Sequence[str]) -> pd.DataFrame:
    """Long rows: cell_id, model, variable, valid_time, value (one location -> dict, several -> list;
    with several models each key has a `_<model>` suffix)."""
    locations = payload if isinstance(payload, list) else [payload]
    if len(locations) != len(cell_ids):
        raise ValueError(f"response has {len(locations)} locations for {len(cell_ids)} cells")
    multi = len(models) > 1
    frames = []
    for cell_id, loc in zip(cell_ids, locations):
        hourly = loc["hourly"]
        times = pd.to_datetime(hourly["time"]).tz_localize("UTC")
        for m in models:
            for v in variables:
                col = f"{v}_{m}" if multi else v
                if col not in hourly:
                    continue                                   # a model may not offer a variable
                frames.append(pd.DataFrame({"cell_id": cell_id, "model": m, "variable": v, "valid_time": times,
                                            "value": pd.to_numeric(pd.Series(hourly[col]), errors="coerce").to_numpy()}))
    return pd.concat(frames, ignore_index=True)


def window_starts(now: pd.Timestamp, n_days: int, issue_hour_utc: int) -> List[pd.Timestamp]:
    """The next n_days prediction windows: the first starts at the next issue hour after `now`."""
    first = now.normalize() + pd.Timedelta(hours=issue_hour_utc)
    if first <= now:
        first += pd.Timedelta(days=1)
    return [first + pd.Timedelta(days=k) for k in range(n_days)]


def lead_days(now: pd.Timestamp, start: pd.Timestamp) -> int:
    return max(1, int(math.ceil((start - now) / pd.Timedelta(days=1))))


def confidence(lead: int, bands: Dict[str, int]) -> str:
    """bands: label -> largest lead it covers, e.g. {"final": 1, "medium": 3, "low": 7}; beyond = very_low."""
    for label, upto in sorted(bands.items(), key=lambda kv: kv[1]):
        if lead <= upto:
            return label
    return "very_low"


def window_rows(fc: pd.DataFrame, start: pd.Timestamp, now: pd.Timestamp, window_hours: int = 24) -> pd.DataFrame:
    """Forecast rows of one window in the shape select_for_window gives, keeping per cell only the
    models that cover every hour of the window with every variable."""
    end = start + pd.Timedelta(hours=window_hours)
    w = fc[(fc.valid_time >= start) & (fc.valid_time < end) & fc.value.notna()].copy()
    full = w.groupby(["cell_id", "model", "variable"]).valid_time.nunique()
    nvar = fc.groupby("model").variable.nunique()
    ok = full[full == window_hours].reset_index().groupby(["cell_id", "model"]).variable.size()
    ok = ok[ok == ok.index.get_level_values("model").map(nvar).to_numpy()]
    keep = set(ok.index)
    w = w[[(c, m) in keep for c, m in zip(w.cell_id, w.model)]]
    w["lead_offset_days"] = lead_days(now, start)
    w["available_at"] = now
    w["issue_time"] = start
    return w


def antecedent(fc: pd.DataFrame, obs: Optional[pd.DataFrame], start: pd.Timestamp, cells: Sequence[str],
               latency: pd.Timedelta, hours: Sequence[int] = (6, 24, 72)) -> pd.DataFrame:
    """ante_rain_<h>h per cell for a window starting at `start`, over [cutoff - h, cutoff) with
    cutoff = start - latency (the training rule). Observed rain up to each cell's last observation,
    then the forecast (mean over models of hourly totals; an hourly value at t covers (t-1h, t])."""
    cutoff = start - latency
    longest = max(hours)
    rain = fc[fc.variable == "precipitation"].groupby(["cell_id", "valid_time"]).value.mean()
    out = []
    for c in cells:
        last_obs = cutoff - pd.Timedelta(hours=longest)
        o = None
        if obs is not None and len(obs):
            o = obs[(obs.cell_id == c) & (obs.obs_start >= cutoff - pd.Timedelta(hours=longest)) & (obs.obs_end <= cutoff)]
            if len(o):
                last_obs = o.obs_end.max()
        r = rain.xs(c, level="cell_id") if c in rain.index.get_level_values("cell_id") else pd.Series(dtype=float)
        row = {"cell_id": c}
        covered = 0.0
        for h in hours:
            lo = cutoff - pd.Timedelta(hours=h)
            obs_mm = float(o[o.obs_start >= lo].rain_mm.sum()) if o is not None and len(o) else 0.0
            f = r[(r.index > max(lo, last_obs)) & (r.index <= cutoff)]
            fc_hours = len(f)
            obs_hours = max(0.0, (last_obs - lo) / pd.Timedelta(hours=1)) if o is not None and len(o) else 0.0
            row[f"ante_rain_{h}h"] = obs_mm + float(f.sum())
            if h == longest:
                covered = min(float(h), obs_hours + fc_hours)
                row["ante_forecast_hours"] = fc_hours
        row["miss_ante_hours"] = max(0.0, longest - covered)
        out.append(row)
    return pd.DataFrame(out)


def level(category: str, p: float, amber: float, red: float) -> str:
    """Same rule as the API's draft warnings: Warning -> yellow/amber/red by calibrated probability."""
    if category == "insufficient_data":
        return "unknown"
    if category == "low":
        return "none"
    if category == "review":
        return "watch"
    if p is None or (isinstance(p, float) and np.isnan(p)):
        return "yellow"
    return "red" if p >= red else "amber" if p >= amber else "yellow"


def payload(issued_at: pd.Timestamp, days: List[Dict], levels: pd.DataFrame, cells: pd.DataFrame,
            versions: Dict[str, str], feature_version: str, grid_version: str, notes: List[str],
            area_names: Optional[Dict[str, str]] = None) -> Dict:
    """The JSON contract read by the C# OutlookService."""
    def num(x):
        return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), 4)

    return {
        "kind": "outlook",
        "issued_at": issued_at.isoformat(),
        "model_versions": versions,
        "feature_version": feature_version,
        "grid_version": grid_version,
        "notes": notes,
        "cells": [{"cell_id": r.cell_id, "lat": round(float(r.centroid_lat), 6), "lon": round(float(r.centroid_lon), 6),
                   "area": (area_names or {}).get(r.cell_id)} for r in cells.itertuples()],
        "days": days,
        "levels": [{"cell_id": r.cell_id, "hazard": r.hazard, "day": int(r.day), "level": r.level,
                    "probability": num(r.probability), "category": r.risk_category} for r in levels.itertuples()],
    }
