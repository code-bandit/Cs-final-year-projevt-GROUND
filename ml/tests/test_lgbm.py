import numpy as np
import pandas as pd
import pytest

from ground.features.table import FEATURES, SPEC
from ground.models import lgbm


def frame(split="train", n=800, seed=0, contradict=False):
    rng = np.random.default_rng(seed)
    df = pd.DataFrame({c: rng.normal(size=n) for c in FEATURES})
    for c in ("ante_rain_6h", "ante_rain_24h", "ante_rain_72h"):
        df[c] = np.nan
    df["miss_ante_hours"] = 72.0
    rain, low = rng.uniform(0, 60, n), rng.uniform(0, 1, n)
    df["wx_fc_rain_window_sum"], df["phy_low_hand_frac"] = rain, low
    logit = -6 + 0.12 * rain + 4 * low
    if contradict:                      # data where very heavy rain looks "safer": physics says no
        logit = np.where(rain > 45, logit - 6, logit)
    y = (rng.uniform(size=n) < 1 / (1 + np.exp(-logit))).astype(int)
    df["label"] = pd.array(y, dtype="Int64")
    df.loc[df.index % 7 == 0, "label"] = pd.NA
    df["split"] = split
    df["cv_block"] = [f"k{i % 8}" for i in range(n)]
    return df


def test_constraints_come_from_the_spec():
    feats = ["wx_fc_rain_window_sum", "phy_hand_p10", "wx_fc_twb_max_window", "built_drain_km_per_km2"]
    assert lgbm.monotone_vector(feats, "flood") == [1, -1, 0, 0]
    assert lgbm.monotone_vector(feats, "heat") == [0, 0, 1, 0]


def test_fit_learns_the_signal_with_zero_violations():
    m = lgbm.fit(frame(), "flood", "all")
    assert "ante_rain_24h" in m.dropped and m.cv_scores
    assert m.monotone[m.features.index("wx_fc_rain_window_sum")] == 1
    assert m.model.get_params()["scale_pos_weight"] > 0
    dev = frame("development", seed=1)
    m.threshold = lgbm.choose_threshold(m, dev)
    rep = lgbm.evaluate(m, dev).iloc[0]
    assert rep.pr_auc > rep.prevalence + 0.3
    assert sum(lgbm.monotone_violations(m, dev).values()) == 0


def test_more_rain_never_lowers_flood_risk_even_when_the_data_disagree():
    m = lgbm.fit(frame(contradict=True), "flood", "weather")
    row = frame("development", seed=2).iloc[[0]]
    grid = pd.concat([row.assign(wx_fc_rain_window_sum=r) for r in np.linspace(0, 60, 61)])
    p = m.predict_proba(grid)
    assert np.all(np.diff(p) >= -1e-12)


def test_training_split_only_and_both_classes_needed():
    with pytest.raises(ValueError, match="training split only"):
        lgbm.fit(pd.concat([frame(), frame("development")]), "flood")
    with pytest.raises(ValueError, match="need both"):
        lgbm.fit(frame().assign(label=pd.array([1] * 800, dtype="Int64")), "flood")


def test_every_flood_constraint_in_the_spec_is_a_real_feature():
    names = {f.name for f in SPEC if f.monotone["flood"]}
    assert names <= set(FEATURES) and "phy_slope_mean" in names
