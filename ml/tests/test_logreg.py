import numpy as np
import pandas as pd
import pytest

from ground.features.table import FEATURES
from ground.models import logreg


def frame(split="train", n=600, seed=0):
    rng = np.random.default_rng(seed)
    df = pd.DataFrame({c: rng.normal(size=n) for c in FEATURES})
    for c in ("ante_rain_6h", "ante_rain_24h", "ante_rain_72h"):
        df[c] = np.nan                                       # IMERG not downloaded yet
    df["miss_ante_hours"] = 72.0                             # constant
    rain = rng.uniform(0, 60, n)
    low = rng.uniform(0, 1, n)
    df["wx_fc_rain_window_sum"], df["phy_low_hand_frac"] = rain, low
    logit = -6 + 0.12 * rain + 4 * low
    y = (rng.uniform(size=n) < 1 / (1 + np.exp(-logit))).astype(int)
    df["label"] = pd.array(y, dtype="Int64")
    df.loc[df.index % 7 == 0, "label"] = pd.NA
    df["split"] = split
    df["cv_block"] = [f"k{i % 8}" for i in range(n)]
    return df


def test_fit_learns_the_signal_and_drops_empty_features():
    m = logreg.fit(frame(), "flood", "all")
    assert "ante_rain_24h" in m.dropped and "miss_ante_hours" in m.dropped
    assert m.C in logreg.C_GRID and m.cv_scores
    co = m.coefficients().set_index("feature")
    assert co.loc["wx_fc_rain_window_sum", "coef"] > 0 and co.loc["wx_fc_rain_window_sum", "sign_matches"]
    assert co.loc["phy_low_hand_frac", "coef"] > 0
    dev = frame("development", seed=1)
    m.threshold = logreg.choose_threshold(m, dev)
    rep = logreg.evaluate(m, dev).iloc[0]
    assert rep.pr_auc > rep.prevalence + 0.3 and 0 < m.threshold < 1


def test_weather_set_leaves_out_terrain_and_built():
    m = logreg.fit(frame(), "flood", "weather")
    assert not [f for f in m.features if f.startswith(("phy_", "built_"))]
    assert "wx_fc_rain_window_sum" in m.features


def test_training_split_only_and_both_classes_needed():
    with pytest.raises(ValueError, match="training split only"):
        logreg.fit(pd.concat([frame(), frame("development")]), "flood")
    for only in (0, 1):
        one = frame().assign(label=pd.array([only] * 600, dtype="Int64"))
        with pytest.raises(ValueError, match="need both"):
            logreg.fit(one, "flood")


def test_unknown_labels_never_enter_the_fit():
    df = frame()
    df.loc[df.label.isna(), "wx_fc_rain_window_sum"] = 1e6   # would dominate if unknowns leaked in
    m = logreg.fit(df, "flood", "weather")
    assert np.isfinite(m.pipeline.named_steps["scale"].mean_).all()
    assert m.pipeline.named_steps["scale"].mean_[m.features.index("wx_fc_rain_window_sum")] < 100
