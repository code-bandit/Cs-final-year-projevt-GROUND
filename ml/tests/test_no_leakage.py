"""§9.2 checks: a clean run passes; each kind of leakage is caught."""
import pandas as pd
import pytest

from conftest import utc
from ground.evaluation import checks


def clean_predictions():
    t = pd.Series([utc("2025-09-01 12:00"), utc("2025-09-02 12:00")])
    return pd.DataFrame({
        "issue_time": t, "window_start": t, "window_end": t + pd.Timedelta(hours=24),
        "max_available_at": t - pd.Timedelta(hours=2),
        "split": "development", "model_version": "m1", "feature_version": "f1",
    })


def fit(end="2025-07-31 12:00"):
    return pd.DataFrame({"window_start": [utc("2024-01-02 12:00")], "window_end": [utc(end)]})


def inputs(**over):
    base = dict(predictions=clean_predictions(), model_fit_windows=fit(), label_model_fit_windows=fit(),
                weather_sources={"open-meteo-previous-runs"}, rain_products={"imerg-early"},
                feature_record_ids={1, 2}, evidence_record_ids={10})
    base.update(over)
    return checks.RunInputs(**base)


def test_clean_run_passes(experiment):
    checks.run_all(inputs(), experiment.splits)


def test_late_input_is_caught(experiment):
    p = clean_predictions()
    p.loc[0, "max_available_at"] = p.loc[0, "issue_time"] + pd.Timedelta(minutes=1)
    with pytest.raises(checks.LeakageError, match="after issue time"):
        checks.run_all(inputs(predictions=p), experiment.splits)


@pytest.mark.parametrize("over,match", [
    (dict(weather_sources={"historical_stitched"}), "forbidden weather"),
    (dict(rain_products={"imerg-final"}), "revised rainfall"),
    (dict(model_fit_windows=fit("2025-09-01 12:00")), "model was fitted"),
    (dict(label_model_fit_windows=fit("2025-08-10 12:00")), "label model was fitted"),
    (dict(feature_record_ids={1, 10}), "label-evidence"),
])
def test_each_leak_is_caught(experiment, over, match):
    with pytest.raises(checks.LeakageError, match=match):
        checks.run_all(inputs(**over), experiment.splits)


def test_window_in_gap_is_caught(experiment):
    p = clean_predictions()
    p.loc[0, ["issue_time", "window_start"]] = utc("2025-08-03 12:00")
    p.loc[0, "window_end"] = utc("2025-08-04 12:00")
    p.loc[0, "max_available_at"] = utc("2025-08-03 10:00")
    with pytest.raises(checks.LeakageError, match="outside their stated split"):
        checks.run_all(inputs(predictions=p), experiment.splits)


def test_same_year_embedding_is_caught():
    p = clean_predictions().assign(emb_year=[2024, 2025])
    assert checks.yearly_lag(p, 1)
    assert not checks.yearly_lag(p.assign(emb_year=[2024, 2024]), 1)


def test_missing_provenance_is_caught(experiment):
    p = clean_predictions().drop(columns="model_version")
    with pytest.raises(checks.LeakageError, match="model_version"):
        checks.run_all(inputs(predictions=p), experiment.splits)


def test_all_failures_are_reported_together(experiment):
    with pytest.raises(checks.LeakageError) as e:
        checks.run_all(inputs(weather_sources={"era5"}, feature_record_ids={10}), experiment.splits)
    assert "forbidden weather" in str(e.value) and "label-evidence" in str(e.value)
