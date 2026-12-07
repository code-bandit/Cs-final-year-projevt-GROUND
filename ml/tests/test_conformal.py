import math

import numpy as np
import pandas as pd
import pytest

from ground.evaluation import metrics
from ground.models import calibrate, conformal


def test_threshold_is_the_finite_sample_quantile():
    scores = np.arange(1, 20) / 100                    # 0.01 .. 0.19, n = 19
    # k = ceil((19 + 1) * 0.9) = 18 -> the 18th smallest
    assert conformal.class_threshold(scores, 0.10) == pytest.approx(0.18)


def test_too_few_cases_means_infinite_threshold_and_not_estimable():
    assert conformal.min_count(0.10) == 9
    assert math.isinf(conformal.class_threshold([0.1] * 8, 0.10))
    p = np.r_[np.full(5, 0.9), np.full(200, 0.1)]
    y = np.r_[np.ones(5, int), np.zeros(200, int)]
    cp = conformal.MondrianConformal(0.10).fit(p, y)
    assert not cp.estimable(1) and cp.estimable(0)
    assert cp.sets([0.0, 0.5, 1.0]).has_impact.all()          # impact is in every set
    cov = conformal.coverage(cp, p, y).set_index("class")
    assert cov.loc["impact", "estimable"].startswith("no")


def test_class_conditional_coverage_holds_on_fresh_data():
    """Average per-class coverage over repeated draws stays at or above 1 - alpha."""
    rng = np.random.default_rng(0)
    cov1, cov0 = [], []
    for _ in range(200):
        def draw(n):
            p = rng.beta(0.6, 3.0, n)                         # rare impact, calibrated by construction
            return p, (rng.uniform(size=n) < p).astype(int)
        p_cal, y_cal = draw(1500)
        p_new, y_new = draw(1500)
        cp = conformal.MondrianConformal(0.10).fit(p_cal, y_cal)
        s = cp.sets(p_new)
        cov1.append(s.has_impact[y_new == 1].mean())
        cov0.append(s.has_no_impact[y_new == 0].mean())
    assert np.mean(cov1) >= 0.895 and np.mean(cov0) >= 0.895


def test_warning_levels_follow_the_set():
    cp = conformal.MondrianConformal(0.10)
    cp.q, cp.n = {1: 0.6, 0: 0.6}, {1: 50, 0: 500}
    assert cp.levels([0.95, 0.5, 0.05]).tolist() == ["Warning", "Watch", "No alert"]
    cp.q = {1: 0.2, 0: 0.2}                                     # tight thresholds can give an empty set
    assert cp.levels([0.5]).tolist() == ["Watch"] and cp.sets([0.5]).sum(axis=1).iloc[0] == 0


def test_clopper_pearson_known_value():
    lo, hi = conformal.clopper_pearson(0, 10)
    assert lo == 0.0 and hi == pytest.approx(0.3085, abs=1e-3)


def test_calibration_repairs_overconfident_scores():
    rng = np.random.default_rng(1)
    n = 3000
    true_p = rng.beta(0.8, 3.0, n)
    y = (rng.uniform(size=n) < true_p).astype(int)
    raw = np.clip(true_p ** 0.4, 0, 1)                           # overconfident: pushes everything up
    days = pd.date_range("2025-08-08", periods=n, freq="h", tz="UTC")
    method, cv = calibrate.choose_method(raw, y, days)
    assert method in ("platt", "isotonic") and cv[method] < cv["none"]
    oof = calibrate.cross_fit(raw, y, days, method)
    assert metrics.ece(y, oof) < metrics.ece(y, raw) / 2
    assert len(set(calibrate.day_folds(list(days), 4))) == 4


def test_ece_matches_a_hand_calculation():
    # bins 9, 1, 8, 3 -> gaps 0.1, 0.1, 0.2, 0.3 -> mean 0.175
    assert metrics.ece([1, 0, 1, 0], [0.9, 0.1, 0.8, 0.3]) == pytest.approx(0.175)
