"""§2.1 forecast availability rule, on synthetic responses shaped like the Previous Runs API."""
from datetime import date

import pandas as pd
import pytest

from conftest import utc
from ground.features.weather import window_features
from ground.ingest import openmeteo


def payload(start: str, hours: int, variables, max_n, value_fn, models=("best_match",)):
    times = pd.date_range(start, periods=hours, freq="h")
    hourly = {"time": [t.strftime("%Y-%m-%dT%H:%M") for t in times]}
    multi = len(models) > 1
    for m in models:
        for v in variables:
            for n in range(1, max_n + 1):
                hourly[openmeteo.column_name(v, n, m, multi)] = [value_fn(m, n, t) for t in times]
    return {"latitude": 6.5, "longitude": 3.4, "hourly": hourly}


def test_params_never_request_the_stitched_day0_variable():
    p = openmeteo.build_params([6.5], [3.4], date(2024, 6, 1), date(2024, 6, 2), ["precipitation"], ["best_match"], 3)
    requested = p["hourly"].split(",")
    assert requested == ["precipitation_previous_day1", "precipitation_previous_day2", "precipitation_previous_day3"]
    assert p["timezone"] == "GMT"


def test_available_at_is_run_start_plus_delay():
    vt = pd.Series([utc("2024-06-02 06:00")])
    assert openmeteo.available_at(vt, 1, 6).iloc[0] == utc("2024-06-01 12:00")
    assert openmeteo.available_at(vt, 2, 6).iloc[0] == utc("2024-05-31 12:00")


def test_window_uses_day1_until_delay_then_falls_back_to_day2():
    # Value encodes N, so the chosen offset is visible in the output.
    rows = openmeteo.parse_response(
        payload("2024-06-01 00:00", 72, ["precipitation"], 3, lambda m, n, t: float(n)),
        ["c1"], ["precipitation"], ["best_match"], 3, delay_hours=6, retrieved_at=utc("2026-10-29"),
    )
    T = utc("2024-06-02 12:00")
    sel = openmeteo.select_for_window(rows, T)

    assert len(sel) == 24
    assert (sel.available_at <= T).all()
    n_by_hour = dict(zip((sel.valid_time - T) / pd.Timedelta(hours=1), sel.lead_offset_days))
    # day1 available_at = h - 24 h + 6 h <= T  <=>  h <= T + 18 h
    assert all(n_by_hour[h] == 1 for h in range(0, 19))
    assert all(n_by_hour[h] == 2 for h in range(19, 24))


def test_missing_day1_value_falls_back_to_day2():
    rows = openmeteo.parse_response(
        payload("2024-06-01 00:00", 72, ["precipitation"], 2,
                lambda m, n, t: None if (n == 1 and t.hour == 13) else 1.0),
        ["c1"], ["precipitation"], ["best_match"], 2, delay_hours=6, retrieved_at=utc("2026-10-29"),
    )
    sel = openmeteo.select_for_window(rows, utc("2024-06-02 12:00"))
    assert sel.loc[sel.valid_time == utc("2024-06-02 13:00"), "lead_offset_days"].item() == 2


def test_multi_model_keys_and_spread():
    models = ("model_a", "model_b")
    rows = openmeteo.parse_response(
        payload("2024-06-01 00:00", 72, ["precipitation"], 2,
                lambda m, n, t: 1.0 if m == "model_a" else 3.0, models=models),
        ["c1"], ["precipitation"], list(models), 2, delay_hours=6, retrieved_at=utc("2026-10-29"),
    )
    T = utc("2024-06-02 12:00")
    feats = window_features(openmeteo.select_for_window(rows, T), ["c1"]).set_index("cell_id")
    assert feats.loc["c1", "wx_fc_rain_window_sum"] == pytest.approx(48.0)   # mean of 24 and 72
    assert feats.loc["c1", "wx_fc_model_spread"] == pytest.approx(24.0)
    assert feats.loc["c1", "miss_fc_hours"] == 0
    assert feats.loc["c1", "max_available_at"] <= T


def test_a_model_absent_for_the_whole_window_counts_as_missing():
    rows = openmeteo.parse_response(
        payload("2024-06-01 00:00", 72, ["precipitation"], 2, lambda m, n, t: 1.0),
        ["c1"], ["precipitation"], ["model_a"], 2, delay_hours=6, retrieved_at=utc("2026-10-29"),
    )
    sel = openmeteo.select_for_window(rows, utc("2024-06-02 12:00"))
    f = window_features(sel, ["c1"], models=["model_a", "model_b"]).set_index("cell_id").loc["c1"]
    assert f.miss_fc_hours == 24 and f.n_fc_models == 1
    f = window_features(sel, ["c1"], models=["model_a"]).set_index("cell_id").loc["c1"]
    assert f.miss_fc_hours == 0 and f.n_fc_models == 1


def test_cell_without_forecasts_is_missing_not_dry():
    rows = openmeteo.parse_response(
        payload("2024-06-01 00:00", 72, ["precipitation"], 2, lambda m, n, t: 2.0),
        ["c1"], ["precipitation"], ["best_match"], 2, delay_hours=6, retrieved_at=utc("2026-10-29"),
    )
    feats = window_features(openmeteo.select_for_window(rows, utc("2024-06-02 12:00")), ["c1", "c2"])
    c2 = feats.set_index("cell_id").loc["c2"]
    assert pd.isna(c2.wx_fc_rain_window_sum) and c2.miss_fc_hours == 24


def test_response_location_count_must_match_cells():
    with pytest.raises(ValueError, match="locations"):
        openmeteo.parse_response(
            payload("2024-06-01 00:00", 24, ["precipitation"], 1, lambda m, n, t: 0.0),
            ["c1", "c2"], ["precipitation"], ["best_match"], 1, 6, utc("2026-10-29"),
        )
