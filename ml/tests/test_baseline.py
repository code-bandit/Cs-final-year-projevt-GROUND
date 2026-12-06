import numpy as np
import pandas as pd
import pytest

from conftest import utc
from ground.evaluation import metrics
from ground.models import baseline


def test_average_precision_matches_a_hand_calculation():
    # ranks 1..4: precision 1, 1/2, 2/3, 1/2; recall steps at ranks 1 and 3 -> 0.5*1 + 0.5*2/3
    assert metrics.average_precision([1, 0, 1, 0], [0.9, 0.8, 0.7, 0.1]) == pytest.approx(5 / 6)
    # tied scores are one threshold, not an arbitrary order
    assert metrics.average_precision([1, 0], [0.5, 0.5]) == pytest.approx(0.5)


def test_binary_scores_and_brier():
    s = metrics.binary_scores([1, 1, 0, 0], [1, 0, 1, 0])
    assert (s["tp"], s["fp"], s["fn"], s["tn"]) == (1, 1, 1, 1)
    assert s["pod"] == 0.5 and s["far"] == 0.5 and s["csi"] == pytest.approx(1 / 3)
    assert metrics.brier([1, 0], [0.8, 0.2]) == pytest.approx(0.04)


def test_unknowns_are_counted_but_never_scored():
    lab = pd.Series([1, 0, None, None], dtype="Int64")
    out = metrics.evaluate(lab, pd.Series([1, 1, 1, 1]))
    assert (out["positives"], out["negatives"], out["unknowns"]) == (1, 1, 2)
    assert out["fp"] == 1 and out["tp"] == 1                  # the two unknown rows are not false alarms


def table(split="train", n=400, seed=0):
    rng = np.random.default_rng(seed)
    rain = rng.uniform(0, 60, n)
    low = rng.uniform(0, 1, n)
    label = ((rain >= 20) & (low >= 0.5)).astype(int)
    df = pd.DataFrame({"wx_fc_rain_window_sum": rain, "phy_low_hand_frac": low, "split": split,
                       "label": pd.array(label, dtype="Int64"),
                       "window_end": utc("2024-06-01 12:00") + pd.to_timedelta(np.arange(n) % 300, unit="D"),
                       "observed_rain_mm": rain})
    df.loc[df.index % 5 == 0, "label"] = pd.NA               # some unknowns
    return df


def test_fit_recovers_the_rule_on_training_data():
    m = baseline.fit(table(), "flood")
    assert m.fit_score == pytest.approx(1.0)
    dev = table("development", seed=1)
    rep = baseline.evaluate(m, dev, rainy_window_mm=10.0)
    allk = rep.iloc[0]
    assert allk.pod > 0.9 and allk.far < 0.1 and allk.unknowns == int(dev.label.isna().sum())
    assert rep.iloc[1].stratum.startswith("rainy windows")


def test_fit_refuses_anything_but_train_and_needs_positives():
    with pytest.raises(ValueError, match="training split only"):
        baseline.fit(pd.concat([table(), table("development")]), "flood")
    none = table().assign(label=pd.array([0] * 400, dtype="Int64"))
    with pytest.raises(ValueError, match="no known positive"):
        baseline.fit(none, "flood")


def test_missing_input_never_raises_a_warning():
    m = baseline.RuleBaseline("flood", {"wx_fc_rain_window_sum": 10.0, "phy_low_hand_frac": 0.2})
    df = pd.DataFrame({"wx_fc_rain_window_sum": [np.nan, 30.0], "phy_low_hand_frac": [0.9, 0.9]})
    assert m.predict(df).tolist() == [0, 1]


def test_heat_rule_uses_forecast_wet_bulb():
    m = baseline.RuleBaseline("heat", {"wx_fc_twb_max_window": 28.0})
    assert m.predict(pd.DataFrame({"wx_fc_twb_max_window": [27.9, 28.0]})).tolist() == [0, 1]
