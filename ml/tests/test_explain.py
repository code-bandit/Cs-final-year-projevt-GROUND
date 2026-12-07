import numpy as np
import pandas as pd
import pytest

from ground.models import explain, lgbm, stack
from ground.spatial import graph
from test_lgbm import frame
from test_stack import chain_frame


@pytest.fixture(scope="module")
def lgbm_model():
    return lgbm.fit(frame(), "flood", "all")


def test_treeshap_adds_up_to_the_raw_score(lgbm_model):
    dev = frame("development", seed=1)
    c = explain.lgbm_contributions(lgbm_model, dev)
    raw = lgbm_model.model.booster_.predict(dev[lgbm_model.features].astype(float), raw_score=True)
    assert np.allclose(c.sum(axis=1), raw, atol=1e-8)


def test_rain_pushes_risk_up_as_the_constraint_requires(lgbm_model):
    dev = frame("development", seed=1)
    c = explain.lgbm_contributions(lgbm_model, dev)
    order = dev.wx_fc_rain_window_sum.sort_values().index
    shap_rain = c.loc[order, "wx_fc_rain_window_sum"].to_numpy()
    assert np.all(np.diff(shap_rain) >= -1e-9) or np.corrcoef(dev.loc[order, "wx_fc_rain_window_sum"], shap_rain)[0, 1] > 0.9
    imp = explain.global_importance(c)
    assert imp.feature.iloc[0] in ("wx_fc_rain_window_sum", "phy_low_hand_frac")


def test_stack_split_is_exact_and_names_the_gnn_term():
    train, cells = chain_frame()
    dev, _ = chain_frame("development", days=40, seed=1)
    Ad = graph.adjacency(pd.DataFrame({"src": cells[:-1], "dst": cells[1:], "weight": 1.0, "kind": "drainage"}),
                         cells, "drainage")
    m = stack.fit(train, Ad, np.zeros((6, 6)), cells, "flood", "all", k=4)
    c = explain.stack_contributions(m, dev, gnn_center=0.3)
    base = m.base_predictions(dev)
    z = m.meta.intercept + sum(cf * explain._logit(base[b]) for b, cf in zip(m.meta.bases, m.meta.coef))
    # exact wherever no base probability is clipped at 1e-6 from 0 or 1
    ok = np.all([(base[b] > 1e-6) & (base[b] < 1 - 1e-6) for b in m.meta.bases], axis=0)
    assert ok.sum() > 20
    assert np.allclose(c.sum(axis=1)[ok], z[ok], atol=1e-6)
    assert explain.GNN_TERM in c.columns


def test_drivers_are_plain_language_with_values():
    contrib = pd.DataFrame({"wx_fc_rain_window_sum": [1.2, -0.5], "phy_low_hand_frac": [0.4, -0.1],
                            "built_impervious_frac": [-0.3, 0.2], "expected_value": [-2.0, -2.0]})
    df = pd.DataFrame({"wx_fc_rain_window_sum": [34.0, 2.0], "phy_low_hand_frac": [0.62, 0.1],
                       "built_impervious_frac": [0.3, 0.45]})
    d = explain.top_drivers(contrib, df, k=3)
    assert d.iloc[0].startswith("forecast rain 34 mm in the next 24 hours (+1.20)")
    assert "62% of the cell within 1 m of drainage" in d.iloc[0] and "sealed" not in d.iloc[0]   # negatives left out
    assert d.iloc[1].startswith("sealed surfaces: 45%")
    assert explain.phrase("ante_rain_24h", float("nan")).endswith("(no data)")
