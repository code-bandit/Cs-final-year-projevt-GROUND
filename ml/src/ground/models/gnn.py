"""Graph neural network over drainage and road edges (Chapter 3.4; Kipf and Welling, 2017).

A small relational GCN written in NumPy (the graph has 55 nodes, so no deep-learning framework is
needed; hand-written gradients are checked against finite differences in the tests):

  H = relu( X Ws1 + A_d X Wd1 + A_r X Wr1 + b1 )          per day: X is (cells x features)
  z =       H ws2 + A_d H wd2 + A_r H wr2 + b2            logit per cell
  p = sigmoid(z)

A_d averages each cell's upstream cells (weighted by the catchment area that drains across), A_r its
road neighbours; each relation has its own weights, so the model can learn that water arriving from
upstream matters differently from a busy road next door. Inputs are imputed and scaled exactly as for
the logistic regression (fitted on training rows only). Loss: class-weighted cross-entropy on known
labels only, plus L2. Adam, with early stopping on the last fifth of the training season (by date),
so the development season is never touched while fitting.

The GNN is not monotonic; the monotonic guarantee lives in LightGBM, and the stack reports how often
the combined model breaks a constraint.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ground.evaluation import metrics
from ground.models.logreg import select_features

PARAMS = ("Ws1", "Wd1", "Wr1", "b1", "ws2", "wd2", "wr2", "b2")


def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -40, 40)))


def init_params(n_in: int, hidden: int, seed: int = 0) -> Dict[str, np.ndarray]:
    rng = np.random.default_rng(seed)
    s1, s2 = np.sqrt(2.0 / (3 * n_in)), np.sqrt(1.0 / (3 * hidden))
    return {"Ws1": rng.normal(0, s1, (n_in, hidden)), "Wd1": rng.normal(0, s1, (n_in, hidden)),
            "Wr1": rng.normal(0, s1, (n_in, hidden)), "b1": np.zeros(hidden),
            "ws2": rng.normal(0, s2, hidden), "wd2": rng.normal(0, s2, hidden),
            "wr2": rng.normal(0, s2, hidden), "b2": np.zeros(1)}


def forward(p: Dict[str, np.ndarray], X: np.ndarray, Ad: np.ndarray, Ar: np.ndarray):
    """X: (T, N, F). Returns logits (T, N) and the cache for backward."""
    AdX, ArX = np.einsum("nm,tmf->tnf", Ad, X), np.einsum("nm,tmf->tnf", Ar, X)
    P1 = X @ p["Ws1"] + AdX @ p["Wd1"] + ArX @ p["Wr1"] + p["b1"]
    H = np.maximum(P1, 0.0)
    AdH, ArH = np.einsum("nm,tmh->tnh", Ad, H), np.einsum("nm,tmh->tnh", Ar, H)
    z = H @ p["ws2"] + AdH @ p["wd2"] + ArH @ p["wr2"] + p["b2"][0]
    return z, (X, AdX, ArX, P1, H, AdH, ArH)


def loss_and_grad(p, X, Ad, Ar, y, w, l2: float):
    """Weighted mean cross-entropy over cells with weight w > 0 (known labels), plus L2 on weights."""
    z, (X, AdX, ArX, P1, H, AdH, ArH) = forward(p, X, Ad, Ar)
    norm = w.sum()
    loss = float((w * (np.logaddexp(0, z) - y * z)).sum() / norm)
    dz = w * (_sigmoid(z) - y) / norm
    g = {"ws2": np.einsum("tnh,tn->h", H, dz), "wd2": np.einsum("tnh,tn->h", AdH, dz),
         "wr2": np.einsum("tnh,tn->h", ArH, dz), "b2": np.array([dz.sum()])}
    dH = (np.einsum("tn,h->tnh", dz, p["ws2"])
          + np.einsum("mn,tm,h->tnh", Ad, dz, p["wd2"])
          + np.einsum("mn,tm,h->tnh", Ar, dz, p["wr2"]))
    dP1 = dH * (P1 > 0)
    g["Ws1"] = np.einsum("tnf,tnh->fh", X, dP1)
    g["Wd1"] = np.einsum("tnf,tnh->fh", AdX, dP1)
    g["Wr1"] = np.einsum("tnf,tnh->fh", ArX, dP1)
    g["b1"] = dP1.sum(axis=(0, 1))
    for k in ("Ws1", "Wd1", "Wr1", "ws2", "wd2", "wr2"):
        loss += l2 * float((p[k] ** 2).sum())
        g[k] = g[k] + 2 * l2 * p[k]
    return loss, g


@dataclass
class GNNModel:
    hazard: str
    feature_set: str
    features: List[str]
    dropped: Dict[str, str]
    cell_ids: List[str]
    Ad: np.ndarray
    Ar: np.ndarray
    prep: Pipeline
    params: Dict[str, np.ndarray]
    hidden: int
    epochs_run: int
    best_val_loss: float
    threshold: float = 0.5
    notes: List[str] = field(default_factory=list)

    def tensor(self, df: pd.DataFrame) -> Tuple[np.ndarray, List[pd.Timestamp]]:
        return to_tensor(df, self.features, self.cell_ids, self.prep)

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        """Probabilities aligned with df's rows. Every cell of a day is passed together, because a
        cell's prediction depends on its neighbours' inputs."""
        X, days = self.tensor(df)
        p = _sigmoid(forward(self.params, X, self.Ad, self.Ar)[0])
        di = {d: i for i, d in enumerate(days)}
        ci = {c: i for i, c in enumerate(self.cell_ids)}
        return np.array([p[di[t], ci[c]] for t, c in zip(df.issue_time, df.cell_id)])


def to_tensor(df: pd.DataFrame, features: Sequence[str], cell_ids: Sequence[str], prep: Pipeline):
    """(T, N, F') after imputation and scaling; a day with a cell missing from df gets that cell's
    row imputed (median) so the graph stays whole."""
    days = sorted(df.issue_time.unique())
    full = (pd.MultiIndex.from_product([days, list(cell_ids)], names=["issue_time", "cell_id"]))
    wide = df.set_index(["issue_time", "cell_id"])[list(features)].reindex(full).astype(float)
    Xf = prep.transform(wide)
    return Xf.reshape(len(days), len(cell_ids), -1), days


def labels_tensor(df: pd.DataFrame, days, cell_ids) -> Tuple[np.ndarray, np.ndarray]:
    full = pd.MultiIndex.from_product([list(days), list(cell_ids)], names=["issue_time", "cell_id"])
    lab = df.set_index(["issue_time", "cell_id"]).label.reindex(full)
    known = lab.notna().to_numpy()
    y = lab.fillna(0).astype(float).to_numpy()
    return y.reshape(len(days), len(cell_ids)), known.reshape(len(days), len(cell_ids))


def fit(train: pd.DataFrame, Ad: np.ndarray, Ar: np.ndarray, cell_ids: Sequence[str], hazard: str = "flood",
        feature_set: str = "all", hidden: int = 16, l2: float = 1e-3, lr: float = 0.01, max_epochs: int = 400,
        patience: int = 40, val_frac: float = 0.2, seed: int = 0) -> GNNModel:
    if (train.split != "train").any():
        raise ValueError("the model is fitted on the training split only")
    known = train[train.label.notna()]
    yk = known.label.astype(int).to_numpy()
    if yk.sum() == 0 or yk.sum() == len(yk):
        raise ValueError(f"need both positive and negative known {hazard} labels in train "
                         f"(have {int(yk.sum())} positive, {int((yk == 0).sum())} negative)")
    feats, dropped = select_features(known, feature_set)
    prep = Pipeline([("impute", SimpleImputer(strategy="median", add_indicator=True)), ("scale", StandardScaler())])
    prep.fit(train[feats].astype(float))
    X, days = to_tensor(train, feats, cell_ids, prep)
    y, kn = labels_tensor(train, days, cell_ids)
    pos_w = float((yk == 0).sum() / yk.sum())
    w = np.where(kn, np.where(y == 1, pos_w, 1.0), 0.0)

    # Early stopping on the latest days of the training season (time order, not random).
    cut = int(len(days) * (1 - val_frac))
    tr, va = slice(0, cut), slice(cut, None)
    notes = []
    if w[va].sum() == 0 or (w[va] * y[va]).sum() == 0:
        tr, va = slice(0, len(days)), None
        notes.append("no known positives in the last fifth of train: no early stopping")

    p = init_params(X.shape[2], hidden, seed)
    m = {k: np.zeros_like(v) for k, v in p.items()}
    v_ = {k: np.zeros_like(v) for k, v in p.items()}
    best, best_p, bad, epoch = np.inf, {k: v.copy() for k, v in p.items()}, 0, 0
    b1, b2, eps = 0.9, 0.999, 1e-8
    for epoch in range(1, max_epochs + 1):
        _, g = loss_and_grad(p, X[tr], Ad, Ar, y[tr], w[tr], l2)
        for k in p:
            m[k] = b1 * m[k] + (1 - b1) * g[k]
            v_[k] = b2 * v_[k] + (1 - b2) * g[k] ** 2
            p[k] = p[k] - lr * (m[k] / (1 - b1 ** epoch)) / (np.sqrt(v_[k] / (1 - b2 ** epoch)) + eps)
        if va is None:
            continue
        val = loss_and_grad(p, X[va], Ad, Ar, y[va], w[va], 0.0)[0]
        if val < best - 1e-6:
            best, best_p, bad = val, {k: v.copy() for k, v in p.items()}, 0
        else:
            bad += 1
            if bad >= patience:
                break
    if va is None:
        best_p, best = p, float("nan")
    return GNNModel(hazard, feature_set, feats, dropped, list(cell_ids), Ad, Ar, prep, best_p, hidden,
                    epoch, float(best), notes=notes)


def choose_threshold(model: GNNModel, dev: pd.DataFrame, objective: str = "f1") -> float:
    known = dev[dev.label.notna()]
    if known.empty or known.label.astype(int).sum() == 0:
        return 0.5
    y = known.label.astype(int).to_numpy()
    prob = model.predict_proba(dev)[dev.label.notna().to_numpy()]
    best, best_t = -np.inf, 0.5
    for t in np.unique(prob):
        s = metrics.binary_scores(y, prob >= t)[objective]
        if not np.isnan(s) and s > best:
            best, best_t = s, float(t)
    return best_t


def evaluate(model: GNNModel, df: pd.DataFrame, rainy_window_mm: Optional[float] = None) -> pd.DataFrame:
    p = pd.Series(model.predict_proba(df), index=df.index)
    yhat = (p >= model.threshold).astype(int)
    rows = [{"stratum": "all known windows", **metrics.evaluate(df.label, yhat, p, p)}]
    if rainy_window_mm is not None and "observed_rain_mm" in df:
        rainy = df.observed_rain_mm >= rainy_window_mm
        rows.append({"stratum": f"rainy windows (>= {rainy_window_mm:g} mm)",
                     **metrics.evaluate(df.label[rainy], yhat[rainy], p[rainy], p[rainy])})
    return pd.DataFrame(rows)
