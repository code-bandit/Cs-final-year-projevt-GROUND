import numpy as np
import pandas as pd

from ground.evaluation import active_learning as al
from ground.models.logreg import EMB_FEATURES, FEATURE_SETS, select_features


def _frame(n, seed, split):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(n, 3))
    y = (x[:, 0] + 0.5 * rng.normal(size=n) > 1.2).astype(float)
    return pd.DataFrame({"a": x[:, 0], "b": x[:, 1], "c": x[:, 2], "label": y, "split": split,
                         "window_start": pd.Timestamp("2024-06-01") + pd.to_timedelta(np.arange(n) // 10, "D"),
                         "cv_block": [f"b{i % 4}" for i in range(n)]})


def test_simulation_shapes_and_paired_seeds():
    cfg = al.SimConfig(seed_size=20, seed_positives=4, batch=10, rounds=3, repeats=2)
    cur = al.simulate(_frame(600, 0, "train"), _frame(300, 1, "development"), ["a", "b", "c"], cfg)
    assert set(cur.strategy) == set(al.STRATEGIES)
    assert len(cur) == len(al.STRATEGIES) * cfg.repeats * (cfg.rounds + 1)
    assert cur.groupby(["strategy", "repeat"])["labels"].max().eq(20 + 3 * 10).all()
    # round 0 is the shared seed set, so every strategy starts from the same score
    r0 = cur[cur["round"] == 0].pivot(index="repeat", columns="strategy", values="dev_pr_auc")
    assert np.allclose(r0.to_numpy(), r0.iloc[:, [0]].to_numpy())
    sm = al.summarise(cur)
    assert list(sm.strategy) == list(al.STRATEGIES)
    assert sm.loc[sm.strategy == "random", "aulc_vs_random"].item() == 0


def test_ground_rule_caps_windows():
    rng = np.random.default_rng(0)
    pool = np.arange(100)
    p = np.full(100, 0.5)                       # all equally uncertain
    windows = np.array(["w1"] * 50 + ["w2"] * 50)
    blocks = np.array([f"b{i % 5}" for i in range(100)])
    picked = al._pick("ground", p, pool, windows, blocks, 20, al.SimConfig(max_per_window=3), rng)
    assert len(picked) == 6                     # 3 per window, two windows
    assert len(set(blocks[picked])) >= 3


def test_emb_feature_sets():
    assert "emb" in FEATURE_SETS["all_emb"] and "emb" not in FEATURE_SETS["all"]
    assert all(g in FEATURE_SETS["no_phy"] for g in ("wx", "built", "emb")) and "phy" not in FEATURE_SETS["no_phy"]
    from ground.features.table import FEATURES
    df = pd.DataFrame({c: np.arange(5.0) for c in FEATURES + EMB_FEATURES})
    with_emb, _ = select_features(df, "all_emb")
    without, _ = select_features(df, "all")
    assert set(with_emb) - set(without) == set(EMB_FEATURES)
    assert not set(EMB_FEATURES) & set(select_features(df.drop(columns=EMB_FEATURES), "all_emb")[0])
