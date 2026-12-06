import numpy as np
import pandas as pd
import pytest

from ground.evaluation import metrics
from ground.features.table import FEATURES
from ground.models import stack
from ground.spatial import graph


def test_time_folds_hold_out_every_day_once_with_buffers():
    days = list(pd.date_range("2024-03-01", periods=50, freq="D", tz="UTC"))
    folds = stack.time_folds(days, k=5, buffer_days=3)
    held = [d for _, h in folds for d in h]
    assert sorted(held) == days and len(held) == len(set(held))
    for fit_days, h in folds:
        lo, hi = min(h), max(h)
        assert all(d < lo - pd.Timedelta(days=3) or d > hi + pd.Timedelta(days=3) for d in fit_days)
        assert (max(h) - min(h)).days == len(h) - 1                      # contiguous block


def test_a_base_model_with_negative_weight_is_dropped():
    rng = np.random.default_rng(0)
    y = pd.Series((rng.uniform(size=400) < 0.3).astype(int), dtype="Int64")
    good = np.clip(y.astype(float) * 0.6 + rng.uniform(0, 0.4, 400), 0.01, 0.99)
    bad = 1 - good                                                       # points the wrong way
    oof = pd.DataFrame({"p_lgbm": good, "p_gnn": bad})
    meta = stack.fit_meta(oof, y)
    assert meta.bases == ["lgbm"] and meta.dropped == ["gnn"] and meta.coef[0] > 0


def chain_frame(split="train", days=150, seed=0):
    """c0 -> c1 -> ... -> c5. A cell floods from its own heavy rain OR heavy rain just upstream:
    LightGBM can see the first, only the GNN the second."""
    rng = np.random.default_rng(seed)
    cells = [f"c{i}" for i in range(6)]
    start = pd.Timestamp("2024-03-01 12:00", tz="UTC") + pd.Timedelta(days=0 if split == "train" else 400)
    rows = []
    for d in range(days):
        rain = rng.uniform(0, 60, len(cells))
        for i, c in enumerate(cells):
            upstream = rain[i - 1] if i > 0 else 0.0
            r = {f: 0.0 for f in FEATURES}
            r.update(cell_id=c, issue_time=start + pd.Timedelta(days=d), split=split, cv_block=f"k{i}",
                     window_end=start + pd.Timedelta(days=d + 1), wx_fc_rain_window_sum=rain[i],
                     phy_low_hand_frac=0.5, label=int(rain[i] > 50 or upstream > 45))
            rows.append(r)
    df = pd.DataFrame(rows)
    df["label"] = df.label.astype("Int64")
    return df, cells


def test_stack_combines_what_each_base_model_sees():
    train, cells = chain_frame()
    dev, _ = chain_frame("development", days=80, seed=1)
    edges = pd.DataFrame({"src": cells[:-1], "dst": cells[1:], "weight": 1.0, "kind": "drainage"})
    Ad, Ar = graph.adjacency(edges, cells, "drainage"), np.zeros((6, 6))
    m = stack.fit(train, Ad, Ar, cells, "flood", "all", k=4)
    assert m.oof_scores["oof_rows"] > 0 and all(c > 0 for c in m.meta.coef)
    y = dev.label.astype(int).to_numpy()
    base = m.base_predictions(dev)
    ap = {b: metrics.average_precision(y, p) for b, p in base.items()}
    ap["stack"] = metrics.average_precision(y, m.predict_proba(dev))
    assert ap["stack"] >= max(ap["lgbm"], ap["gnn"]) - 0.02, ap
    m.threshold = stack.choose_threshold(m, dev)
    rep = stack.evaluate(m, dev).iloc[0]
    assert rep.positives + rep.negatives == len(dev)
    viol = stack.monotone_violations(m, dev, n_days=5)
    assert set(viol) == {f for f, s in zip(m.lgbm.features, m.lgbm.monotone) if s != 0}


def test_meta_needs_both_classes_out_of_fold():
    oof = pd.DataFrame({"p_lgbm": [0.2, 0.3], "p_gnn": [0.1, 0.4]})
    with pytest.raises(ValueError, match="both classes"):
        stack.fit_meta(oof, pd.Series([0, 0], dtype="Int64"))
