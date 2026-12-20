import numpy as np
import pandas as pd
import pytest

from ground.labels.heat import danger_level, heat_labels


def test_fixed_level_wins_over_percentile():
    assert danger_level(pd.Series([20.0, 30.0]), 26.5, 90) == 26.5


def test_percentile_uses_only_given_training_values():
    train = pd.Series(np.arange(1, 101, dtype=float))     # 1..100
    assert danger_level(train, None, 90) == pytest.approx(90.1)


def test_level_needs_a_rule_and_data():
    with pytest.raises(ValueError):
        danger_level(pd.Series([25.0]), None, None)
    with pytest.raises(ValueError):
        danger_level(pd.Series([np.nan]), None, 90)
    with pytest.raises(ValueError):
        danger_level(pd.Series([25.0]), None, 100)


def test_labels_are_three_state():
    w = pd.DataFrame({"cell_id": ["a", "b", "c"], "window_start": pd.Timestamp("2024-03-01", tz="UTC"),
                      "split": "train", "obs_twb_max": [27.0, 25.0, np.nan]})
    out = heat_labels(w, 26.0)
    assert out.label.iloc[0] == 1 and out.label.iloc[1] == 0 and np.isnan(out.label.iloc[2])
    assert (out.danger_wetbulb_c == 26.0).all()
