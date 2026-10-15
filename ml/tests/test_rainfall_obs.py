import pandas as pd
import pytest

from conftest import utc
from ground.ingest import rainfall_obs


def hourly_obs(cell, start, hours, product, mm=1.0):
    s = pd.date_range(start, periods=hours, freq="h", tz="UTC")
    return pd.DataFrame({"cell_id": cell, "obs_start": s, "obs_end": s + pd.Timedelta(hours=1),
                         "rain_mm": mm, "product": product})


def test_final_run_cannot_be_a_feature():
    obs = hourly_obs("c1", "2024-06-01", 72, "imerg-final")
    with pytest.raises(ValueError, match="can't be a feature"):
        rainfall_obs.antecedent_features(obs, utc("2024-06-03 12:00"), "imerg-final")


def test_antecedent_windows_end_at_issue_time_minus_latency():
    obs = hourly_obs("c1", "2024-06-01", 96, "imerg-early")
    T = utc("2024-06-04 12:00")
    f = rainfall_obs.antecedent_features(obs, T, "imerg-early").set_index("cell_id").loc["c1"]
    assert f.ante_rain_6h == 6 and f.ante_rain_24h == 24 and f.ante_rain_72h == 72
    assert f.miss_ante_hours == 0
    assert f.max_available_at == T          # last hour ends at T - 4 h, plus 4 h latency
    assert f.max_available_at <= T


def test_observations_after_the_cutoff_are_ignored():
    obs = pd.concat([hourly_obs("c1", "2024-06-01", 96, "imerg-early"),
                     hourly_obs("c1", "2024-06-04 09:00", 3, "imerg-early", mm=100.0)])
    f = rainfall_obs.antecedent_features(obs, utc("2024-06-04 12:00"), "imerg-early").set_index("cell_id")
    assert f.loc["c1", "ante_rain_6h"] == 6


def test_gaps_are_reported():
    obs = hourly_obs("c1", "2024-06-03 12:00", 20, "imerg-early")   # only 20 of 72 h
    f = rainfall_obs.antecedent_features(obs, utc("2024-06-04 12:00"), "imerg-early").set_index("cell_id")
    assert f.loc["c1", "miss_ante_hours"] == 52


def test_label_rain_is_nan_unless_window_fully_observed():
    ws, we = utc("2024-06-02 12:00"), utc("2024-06-03 12:00")
    full = hourly_obs("c1", "2024-06-02 12:00", 24, "imerg-final", mm=0.1)
    partial = hourly_obs("c2", "2024-06-02 12:00", 10, "imerg-final", mm=0.1)
    rain = rainfall_obs.window_rain_for_labels(pd.concat([full, partial]), ws, we)
    assert rain["c1"] == pytest.approx(2.4)
    assert pd.isna(rain["c2"])     # 1 mm from 10 h would wrongly pass as a dry window
