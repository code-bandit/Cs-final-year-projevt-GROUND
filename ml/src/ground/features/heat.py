"""Heat features (§7, D-016): wet-bulb temperature and forecast heat over the prediction window.

Wet-bulb temperature follows Stull (2011), from air temperature T (°C) and relative humidity RH (%):

  Tw = T·atan(0.151977·(RH + 8.313659)^½) + atan(T + RH) − atan(RH − 1.676331)
       + 0.00391838·RH^(3/2)·atan(0.023101·RH) − 4.686035

The formula is stated for RH 5–99% and T −20–50 °C, with errors within about ±1 °C. Humid Lagos
nights often report RH 100%, so RH is clipped to 99% (an error of a few hundredths of a degree);
temperatures outside −20–50 °C give NaN rather than an extrapolated value.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TEMP = "temperature_2m"
RH = "relative_humidity_2m"
HEAT_VARIABLES = (TEMP, RH)


def stull_wetbulb(t_c, rh_pct):
    """Wet-bulb temperature (°C). Accepts scalars or arrays; NaN in, NaN out."""
    t = np.asarray(t_c, dtype=float)
    rh = np.clip(np.asarray(rh_pct, dtype=float), 5.0, 99.0)
    tw = (t * np.arctan(0.151977 * np.sqrt(rh + 8.313659)) + np.arctan(t + rh) - np.arctan(rh - 1.676331)
          + 0.00391838 * rh ** 1.5 * np.arctan(0.023101 * rh) - 4.686035)
    tw = np.where((t < -20) | (t > 50), np.nan, tw)
    return tw if tw.ndim else float(tw)


def hourly_heat(selected: pd.DataFrame) -> pd.DataFrame:
    """Rows chosen by select_for_window -> one row per cell, model and hour with temperature, RH,
    wet-bulb, and the later available_at of the two inputs (a wet-bulb value is only known once
    both are). Hours missing either input are dropped, so they count as missing downstream."""
    h = selected[selected.variable.isin(HEAT_VARIABLES)]
    if h.empty:
        return pd.DataFrame(columns=["cell_id", "model", "valid_time", TEMP, RH, "wetbulb", "available_at",
                                     "lead_offset_days"])
    wide = (h.set_index(["cell_id", "model", "valid_time", "variable"])[["value", "available_at", "lead_offset_days"]]
             .unstack("variable"))
    out = pd.DataFrame(index=wide.index)
    for v in HEAT_VARIABLES:
        out[v] = wide[("value", v)] if ("value", v) in wide else np.nan
    out["available_at"] = wide["available_at"].max(axis=1)
    out["lead_offset_days"] = wide["lead_offset_days"].max(axis=1)
    out = out.dropna(subset=list(HEAT_VARIABLES)).reset_index()
    out["wetbulb"] = stull_wetbulb(out[TEMP], out[RH])
    return out


def heat_window_features(selected: pd.DataFrame, cell_ids, window_hours: int = 24, models=None) -> pd.DataFrame:
    """One row per cell (means over models, like the rain features):

    wx_fc_tmax_window         hottest forecast hour (°C)
    wx_fc_twb_max_window      highest forecast wet-bulb temperature (°C)
    wx_fc_twb_mean_window     mean forecast wet-bulb temperature (°C)
    wx_fc_rh_mean_window      mean forecast relative humidity (%)
    wx_fc_twb_model_spread    std over models of the wet-bulb maximum (NaN with one model)
    miss_heat_hours           window hours without both inputs, worst model; a model in `models`
                              with no hours at all counts as missing for the whole window
    heat_max_available_at     latest available_at among the heat inputs
    """
    hh = hourly_heat(selected)
    per_model = hh.groupby(["cell_id", "model"]).agg(
        tmax=(TEMP, "max"), twb_max=("wetbulb", "max"), twb_mean=("wetbulb", "mean"),
        rh_mean=(RH, "mean"), hours=("wetbulb", "size"),
    )
    hours = per_model.hours
    if models is not None and len(hours):
        present = hours.index.get_level_values("cell_id").unique()
        full = pd.MultiIndex.from_product([present, list(models)], names=["cell_id", "model"])
        hours = hours.reindex(full, fill_value=0)
    g = per_model.groupby(level="cell_id")
    out = pd.DataFrame({
        "wx_fc_tmax_window": g.tmax.mean(),
        "wx_fc_twb_max_window": g.twb_max.mean(),
        "wx_fc_twb_mean_window": g.twb_mean.mean(),
        "wx_fc_rh_mean_window": g.rh_mean.mean(),
        "wx_fc_twb_model_spread": g.twb_max.std(ddof=0).where(g.size() > 1),
        "miss_heat_hours": window_hours - hours.groupby(level="cell_id").min() if len(hours) else np.nan,
    })
    out["heat_max_available_at"] = hh.groupby("cell_id").available_at.max()
    out = out.reindex(pd.Index(list(cell_ids), name="cell_id"))
    out["miss_heat_hours"] = out["miss_heat_hours"].fillna(window_hours)
    return out.reset_index()


def window_wetbulb_for_labels(obs: pd.DataFrame, window_start: pd.Timestamp, window_end: pd.Timestamp) -> pd.DataFrame:
    """Observed (ERA5) heat in [window_start, window_end) per cell, for labelling only.
    A cell gets NaN unless every hour of the window is observed: a partial maximum could fall
    under a danger level and look like a safe day."""
    o = obs[(obs.valid_time >= window_start) & (obs.valid_time < window_end)].dropna(subset=["wetbulb"])
    need = int((window_end - window_start) / pd.Timedelta(hours=1))
    g = o.groupby("cell_id")
    out = pd.DataFrame({"obs_twb_max": g.wetbulb.max(), "obs_tmax": g[TEMP].max(), "hours": g.size()})
    out.loc[out.hours < need, ["obs_twb_max", "obs_tmax"]] = np.nan
    return out.drop(columns="hours").reindex(sorted(obs.cell_id.unique()))
