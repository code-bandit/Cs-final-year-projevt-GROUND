import numpy as np
import pandas as pd

from ground.labels import weak

CFG = weak.WeakConfig(dry_mm=5, heavy_mm=20, extreme_mm=50, low_ground_q=0.5, paved_q=0.5, high_ground_q=0.5)


def frame(rain, low, paved, hand, protocol=None, basis=None):
    n = len(rain)
    return pd.DataFrame({
        "cell_id": [f"c{i % 4}" for i in range(n)], "observed_rain_mm": rain,
        "phy_low_hand_frac": low, "built_impervious_frac": paved, "phy_hand_median": hand,
        "protocol_label": protocol if protocol is not None else [np.nan] * n,
        "negative_basis": basis if basis is not None else [None] * n})


def test_votes_use_rain_and_ground():
    df = frame([1, 10, 30, 30, 60, np.nan], [0.1, 0.1, 0.9, 0.1, 0.1, 0.9], [0.1, 0.1, 0.1, 0.1, 0.1, 0.1],
               [9, 9, 1, 9, 9, 1])
    cut = {"low_hand_frac": 0.5, "impervious": 0.5, "hand_median": 5}
    v = weak.votes(df, CFG, cut)
    assert v.lf_dry.tolist() == [0, -1, -1, -1, -1, -1]
    assert v.lf_light_rain.tolist() == [-1, 0, -1, -1, -1, -1]
    assert v.lf_heavy_low_ground.tolist() == [-1, -1, 1, -1, -1, -1]
    assert v.lf_heavy_high_ground.tolist() == [-1, -1, -1, 0, -1, -1]
    assert v.lf_extreme_rain.tolist() == [-1, -1, -1, -1, 1, -1]
    assert (v.iloc[5] == -1).all()                      # no observed rain: every LF abstains


def test_label_model_recovers_agreeing_votes():
    rng = np.random.default_rng(0)
    y = rng.random(2000) < 0.2
    L = np.full((2000, 3), -1)
    for j, acc in enumerate([0.9, 0.85, 0.8]):
        right = rng.random(2000) < acc
        L[:, j] = np.where(right, y, ~y).astype(int)
    fit = weak.fit_label_model(L)  # prior learnt: these LFs vote both ways
    assert abs(float(fit["prior"]) - 0.2) < 0.05
    assert ((fit["p"] >= 0.5) == y).mean() > 0.9


def test_evidence_overrides_and_no_rain_stays_unknown():
    rain = [1.0] * 6 + [30.0] * 6 + [np.nan]
    low = [0.9] * 13
    df = frame(rain, low, [0.9] * 13, [1] * 13,
               protocol=[0] * 6 + [np.nan] * 5 + [0, np.nan], basis=["dry_window"] * 6 + [None] * 5 + ["evidence_report", None])
    train = pd.Series([True] * 13)
    out, summary = weak.apply(df, CFG, train)
    assert out.label.iloc[11] == 0 and out.label_source.iloc[11] == "evidence"
    assert np.isnan(out.label.iloc[12]) and out.label_source.iloc[12] == "none"
    assert (out.label.iloc[:6] == 0).all() and (out.label.iloc[6:11] == 1).all()
    assert set(summary.lf) == set(weak.LF_NAMES)
