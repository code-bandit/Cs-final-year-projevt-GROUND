"""Forecast-weather features over the prediction window (§7) from rows chosen by
ingest.openmeteo.select_for_window."""
from __future__ import annotations

import pandas as pd

RAIN = "precipitation"


def window_features(selected: pd.DataFrame, cell_ids, window_hours: int = 24, models=None) -> pd.DataFrame:
    """One row per cell:

    wx_fc_rain_window_sum     mean over models of the window rain total (mm)
    wx_fc_rain_window_max_1h  mean over models of the wettest hour (mm)
    wx_fc_model_spread        std over models of the window total (NaN with one model)
    miss_fc_hours             window hours with no usable value, worst model; a model in `models`
                              with no rows at all counts as missing for the whole window
    n_fc_models               models with at least one usable hour
    fc_max_lead_offset_days   largest N used (audit)
    max_available_at          latest available_at among the inputs
    """
    r = selected[selected.variable == RAIN]
    per_model = r.groupby(["cell_id", "model"]).agg(
        total=("value", "sum"), max_1h=("value", "max"), hours=("value", "size")
    )
    hours = per_model.hours
    if models is not None:
        present = hours.index.get_level_values("cell_id").unique()
        full = pd.MultiIndex.from_product([present, list(models)], names=["cell_id", "model"])
        hours = hours.reindex(full, fill_value=0)
    g = per_model.groupby(level="cell_id")
    out = pd.DataFrame(
        {
            "wx_fc_rain_window_sum": g.total.mean(),
            "wx_fc_rain_window_max_1h": g.max_1h.mean(),
            "wx_fc_model_spread": g.total.std(ddof=0).where(g.size() > 1),
            "miss_fc_hours": window_hours - hours.groupby(level="cell_id").min(),
            "n_fc_models": g.size(),
        }
    )
    out["fc_max_lead_offset_days"] = r.groupby("cell_id").lead_offset_days.max()
    out["max_available_at"] = r.groupby("cell_id").available_at.max()

    out = out.reindex(pd.Index(list(cell_ids), name="cell_id"))
    # A cell with no rows at all is fully missing, not zero rain.
    out["miss_fc_hours"] = out["miss_fc_hours"].fillna(window_hours)
    out["n_fc_models"] = out["n_fc_models"].fillna(0).astype(int)
    return out.reset_index()
