import h3
import numpy as np
import pandas as pd
import pytest

from ground.evaluation import metrics
from ground.features.table import FEATURES
from ground.models import gnn
from ground.spatial import graph


# ---------------------------------------------------------------- gradients


def test_hand_written_gradients_match_finite_differences():
    rng = np.random.default_rng(0)
    T, N, F, H = 3, 5, 4, 6
    X = rng.normal(size=(T, N, F))
    Ad = rng.uniform(size=(N, N)) * (rng.uniform(size=(N, N)) < 0.4)
    Ar = rng.uniform(size=(N, N)) * (rng.uniform(size=(N, N)) < 0.4)
    y = (rng.uniform(size=(T, N)) < 0.4).astype(float)
    w = (rng.uniform(size=(T, N)) < 0.8) * rng.uniform(0.5, 2.0, size=(T, N))
    p = gnn.init_params(F, H, seed=1)
    _, g = gnn.loss_and_grad(p, X, Ad, Ar, y, w, l2=0.01)
    eps = 1e-6
    for k in gnn.PARAMS:
        flat = p[k].reshape(-1)
        for i in range(min(flat.size, 6)):
            old = flat[i]
            flat[i] = old + eps
            up = gnn.loss_and_grad(p, X, Ad, Ar, y, w, 0.01)[0]
            flat[i] = old - eps
            down = gnn.loss_and_grad(p, X, Ad, Ar, y, w, 0.01)[0]
            flat[i] = old
            assert g[k].reshape(-1)[i] == pytest.approx((up - down) / (2 * eps), rel=1e-4, abs=1e-7), (k, i)


# ---------------------------------------------------------------- graph edges


def test_drainage_edges_follow_flow_across_the_cell_boundary():
    # 2 x 4 pixels; cell A = columns 0-1, cell B = columns 2-3; everything flows east (code 1)
    fdir = np.full((2, 4), 1)
    acc = np.array([[1.0, 2.0, 3.0, 4.0], [1.0, 2.0, 3.0, 4.0]])
    pixels = pd.DataFrame([{"cell_id": "A" if c < 2 else "B", "row": r, "col": c} for r in range(2) for c in range(4)])
    e = graph.drainage_edges(fdir, acc, pixels)
    assert list(zip(e.src, e.dst)) == [("A", "B")]
    assert e.weight.iloc[0] == pytest.approx(4.0)        # the two boundary pixels (acc 2 + 2) cross
    A = graph.adjacency(e, ["A", "B"], "drainage")
    assert A[1, 0] == 1.0 and A[0, 1] == 0.0             # B listens to A (upstream), not the reverse


def test_road_edges_join_neighbouring_cells_and_skip_minor_roads():
    a = h3.latlng_to_cell(6.50, 3.39, 8)
    b = h3.grid_ring(a, 1)[0]
    (la, lo), (lb, lob) = h3.cell_to_latlng(a), h3.cell_to_latlng(b)
    way = lambda hw: {"type": "way", "tags": {"highway": hw},
                      "geometry": [{"lat": la, "lon": lo}, {"lat": lb, "lon": lob}]}
    e = graph.road_edges([way("primary"), way("footway")], [a, b], 8)
    assert sorted(zip(e.src, e.dst)) == sorted([(a, b), (b, a)]) and (e.weight == 1).all()


# ---------------------------------------------------------------- learning through the graph


def chain_frame(split="train", days=160, seed=0):
    """Cells c0 -> c1 -> ... -> c5 drain in a line. A cell floods when the cell UPSTREAM of it
    gets heavy rain, so only a model that sees the drainage edges can predict it."""
    rng = np.random.default_rng(seed)
    cells = [f"c{i}" for i in range(6)]
    rows = []
    start = pd.Timestamp("2024-03-01 12:00", tz="UTC") + pd.Timedelta(days=0 if split == "train" else 400)
    for d in range(days):
        rain = rng.uniform(0, 60, len(cells))
        for i, c in enumerate(cells):
            upstream = rain[i - 1] if i > 0 else 0.0
            r = {f: 0.0 for f in FEATURES}
            r.update(cell_id=c, issue_time=start + pd.Timedelta(days=d), split=split,
                     wx_fc_rain_window_sum=rain[i], phy_low_hand_frac=0.5 + 0.01 * i,
                     label=int(upstream > 40))
            rows.append(r)
    df = pd.DataFrame(rows)
    df["label"] = df.label.astype("Int64")
    return df, cells


def test_gnn_learns_what_flows_in_from_upstream():
    train, cells = chain_frame()
    dev, _ = chain_frame("development", days=80, seed=1)
    edges = pd.DataFrame({"src": cells[:-1], "dst": cells[1:], "weight": 1.0, "kind": "drainage"})
    Ad = graph.adjacency(edges, cells, "drainage")
    Ar = np.zeros_like(Ad)
    m = gnn.fit(train, Ad, Ar, cells, "flood", "all", hidden=8, max_epochs=300)
    y = dev.label.astype(int).to_numpy()
    ap = metrics.average_precision(y, m.predict_proba(dev))
    no_graph = gnn.fit(train, np.zeros_like(Ad), Ar, cells, "flood", "all", hidden=8, max_epochs=300)
    ap_blind = metrics.average_precision(y, no_graph.predict_proba(dev))
    prevalence = y.mean()
    assert ap > 0.9 and ap_blind < prevalence + 0.15, (ap, ap_blind, prevalence)


def test_predictions_line_up_with_rows_in_any_order():
    train, cells = chain_frame(days=40)
    Ad = graph.adjacency(pd.DataFrame({"src": cells[:-1], "dst": cells[1:], "weight": 1.0, "kind": "drainage"}),
                         cells, "drainage")
    m = gnn.fit(train, Ad, np.zeros_like(Ad), cells, "flood", "all", hidden=4, max_epochs=20)
    shuffled = train.sample(frac=1, random_state=3)
    p1 = pd.Series(m.predict_proba(train), index=train.index)
    p2 = pd.Series(m.predict_proba(shuffled), index=shuffled.index)
    assert np.allclose(p1.sort_index(), p2.sort_index())
