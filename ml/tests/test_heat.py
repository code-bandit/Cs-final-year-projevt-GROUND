import copy
from datetime import date

import numpy as np
import pandas as pd
import pytest

from conftest import utc
from ground.config import ConfigError, parse_experiment
from ground.features import heat


def test_stull_matches_the_paper_example():
    # Stull (2011): T = 20 °C, RH = 50 % gives Tw = 13.7 °C.
    assert heat.stull_wetbulb(20.0, 50.0) == pytest.approx(13.7, abs=0.05)


def test_saturated_air_is_clipped_not_extrapolated():
    assert heat.stull_wetbulb(27.0, 100.0) == pytest.approx(heat.stull_wetbulb(27.0, 99.0))
    assert heat.stull_wetbulb(27.0, 99.0) == pytest.approx(27.0, abs=0.6)    # near-saturated: Tw ≈ T
    assert np.isnan(heat.stull_wetbulb(55.0, 50.0))


def rows(cell, model, start, hours, temp, rh, avail_shift_h=-12):
    t = pd.date_range(start, periods=hours, freq="h", tz="UTC")
    out = []
    for var, val in (("temperature_2m", temp), ("relative_humidity_2m", rh)):
        out.append(pd.DataFrame({"cell_id": cell, "model": model, "variable": var, "valid_time": t,
                                 "lead_offset_days": 1, "value": val,
                                 "available_at": utc(start) + pd.Timedelta(hours=avail_shift_h)}))
    return pd.concat(out, ignore_index=True)


def test_window_features_take_the_hottest_hour_and_average_models():
    sel = pd.concat([rows("c1", "m1", "2024-06-01 12:00", 24, 30.0, 80.0),
                     rows("c1", "m2", "2024-06-01 12:00", 24, 32.0, 80.0)])
    f = heat.heat_window_features(sel, ["c1"], 24, ["m1", "m2"]).set_index("cell_id").loc["c1"]
    tw30, tw32 = heat.stull_wetbulb(30.0, 80.0), heat.stull_wetbulb(32.0, 80.0)
    assert f.wx_fc_tmax_window == pytest.approx(31.0)
    assert f.wx_fc_twb_max_window == pytest.approx((tw30 + tw32) / 2)
    assert f.wx_fc_twb_model_spread == pytest.approx(abs(tw32 - tw30) / 2)
    assert f.miss_heat_hours == 0
    assert f.heat_max_available_at == utc("2024-06-01 00:00")


def test_an_hour_needs_both_temperature_and_humidity():
    sel = rows("c1", "m1", "2024-06-01 12:00", 24, 30.0, 80.0)
    sel = sel[~((sel.variable == "relative_humidity_2m") & (sel.valid_time >= utc("2024-06-02 06:00")))]
    f = heat.heat_window_features(sel, ["c1"], 24, ["m1"]).set_index("cell_id").loc["c1"]
    assert f.miss_heat_hours == 6


def test_absent_model_and_absent_cell_are_missing_not_cool():
    sel = rows("c1", "m1", "2024-06-01 12:00", 24, 30.0, 80.0)
    f = heat.heat_window_features(sel, ["c1", "c2"], 24, ["m1", "m2"]).set_index("cell_id")
    assert f.loc["c1", "miss_heat_hours"] == 24           # m2 had nothing
    assert f.loc["c2", "miss_heat_hours"] == 24 and np.isnan(f.loc["c2", "wx_fc_twb_max_window"])


def test_label_heat_is_nan_unless_the_whole_window_is_observed():
    t = pd.date_range("2024-06-01 12:00", periods=24, freq="h", tz="UTC")
    full = pd.DataFrame({"cell_id": "c1", "valid_time": t, "temperature_2m": 31.0,
                         "relative_humidity_2m": 75.0})
    part = full.iloc[:20].assign(cell_id="c2")
    obs = pd.concat([full, part])
    obs["wetbulb"] = heat.stull_wetbulb(obs.temperature_2m, obs.relative_humidity_2m)
    out = heat.window_wetbulb_for_labels(obs, utc("2024-06-01 12:00"), utc("2024-06-02 12:00"))
    assert out.loc["c1", "obs_twb_max"] == pytest.approx(heat.stull_wetbulb(31.0, 75.0))
    assert np.isnan(out.loc["c2", "obs_twb_max"])


def test_reanalysis_can_never_be_a_forecast_input(experiment):
    raw = copy.deepcopy(experiment.raw)
    raw["forecast"]["models"] = ["gfs_seamless", "era5"]
    with pytest.raises(ConfigError, match="reanalysis"):
        parse_experiment(raw)


def test_heat_needs_its_forecast_variables(experiment):
    raw = copy.deepcopy(experiment.raw)
    raw["forecast"]["variables"] = ["precipitation"]
    with pytest.raises(ConfigError, match="heat needs"):
        parse_experiment(raw)


def test_observed_heat_for_holdout_days_is_locked(experiment, monkeypatch):
    from ground import pipeline
    from ground.evaluation.splits import HoldoutLocked

    monkeypatch.delenv("GROUND_HOLDOUT_UNLOCK", raising=False)
    with pytest.raises(HoldoutLocked):
        pipeline.step_heatobs(experiment, date(2026, 5, 1), date(2026, 5, 2))
