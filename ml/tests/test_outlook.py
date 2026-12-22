import numpy as np
import pandas as pd

from ground.predict import outlook as ol

UTC = "UTC"


def ts(s):
    return pd.Timestamp(s, tz=UTC)


def test_window_starts_begin_at_the_next_issue_hour():
    evening = ts("2026-12-21 19:00")
    w = ol.window_starts(evening, 14, 12)
    assert w[0] == ts("2026-12-22 12:00") and w[-1] == ts("2027-01-04 12:00") and len(w) == 14
    assert ol.window_starts(ts("2026-12-22 08:00"), 2, 12)[0] == ts("2026-12-22 12:00")
    assert ol.lead_days(evening, w[0]) == 1 and ol.lead_days(evening, w[13]) == 14


def test_confidence_bands():
    b = {"final": 1, "medium": 3, "low": 7}
    assert [ol.confidence(n, b) for n in (1, 2, 3, 4, 7, 8, 14)] == ["final", "medium", "medium", "low", "low", "very_low", "very_low"]


def test_levels_follow_the_api_rule():
    assert ol.level("insufficient_data", np.nan, .5, .8) == "unknown"
    assert ol.level("low", .01, .5, .8) == "none"
    assert ol.level("review", .3, .5, .8) == "watch"
    assert [ol.level("high", p, .5, .8) for p in (.3, .6, .9)] == ["yellow", "amber", "red"]


def _fc(models_hours):
    rows = []
    for model, hours in models_hours.items():
        for t in pd.date_range(ts("2026-12-22 00:00"), periods=hours, freq="h"):
            for v in ("precipitation", "temperature_2m", "relative_humidity_2m"):
                rows.append({"cell_id": "c1", "model": model, "variable": v, "valid_time": t,
                             "value": 1.0 if v == "precipitation" else 30.0 if v == "temperature_2m" else 80.0})
    return pd.DataFrame(rows)


def test_window_rows_keep_only_models_covering_the_whole_window():
    fc = _fc({"ecmwf_ifs025": 48, "icon_seamless": 30})          # ICON stops 6 h into the window
    w = ol.window_rows(fc, ts("2026-12-22 12:00"), ts("2026-12-21 19:00"))
    assert set(w.model) == {"ecmwf_ifs025"}
    assert (w.lead_offset_days == 1).all() and (w.available_at == ts("2026-12-21 19:00")).all()
    assert w.valid_time.nunique() == 24


def test_antecedent_uses_observations_then_the_forecast():
    fc = _fc({"ecmwf_ifs025": 48})                               # 1 mm every hour
    start = ts("2026-12-23 04:00")
    lat = pd.Timedelta(hours=4)                                  # cutoff = 2026-12-23 00:00
    obs = pd.DataFrame({"cell_id": "c1", "obs_start": pd.date_range(ts("2026-12-22 18:00"), periods=6, freq="h"),
                        "rain_mm": 10.0})
    obs["obs_end"] = obs.obs_start + pd.Timedelta(hours=1)        # observed up to 2026-12-23 00:00
    a = ol.antecedent(fc, obs, start, ["c1"], lat, (6, 24))
    assert a.ante_rain_6h.iloc[0] == 60.0                        # all observed
    assert a.miss_ante_hours.iloc[0] == 0
    a2 = ol.antecedent(fc, None, start, ["c1"], lat, (6, 24))
    assert a2.ante_rain_6h.iloc[0] == 6.0 and a2.ante_forecast_hours.iloc[0] == 24   # forecast only


def test_parse_live_reads_multi_model_keys():
    times = ["2026-12-22T00:00", "2026-12-22T01:00"]
    loc = {"hourly": {"time": times, "precipitation_gfs_seamless": [0.1, None], "precipitation_icon_seamless": [0.0, 0.2]}}
    df = ol.parse_live([loc], ["c1"], ["precipitation"], ["gfs_seamless", "icon_seamless"])
    assert len(df) == 4 and df.value.isna().sum() == 1
    assert str(df.valid_time.dt.tz) == "UTC"
