"""Probability calibration on the development season (§8 Stage C, RQ4).

Methods: none, Platt (logistic on the log-odds) and isotonic. The method is chosen by Brier score
**cross-validated over time folds of the development season**: scoring on the data a calibrator was
fitted to would always favour isotonic, which overfits. The deployed calibrator is then refitted on the
whole development season. Cross-fitted (out-of-fold) calibrated probabilities are also returned, so the
conformal thresholds can be computed on data the calibrator did not learn from.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Sequence, Tuple

import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression

from ground.evaluation import metrics

METHODS = ("none", "platt", "isotonic")
EPS = 1e-6


def _logit(p):
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    return np.log(p / (1 - p))


@dataclass
class Calibrator:
    method: str
    model: object = None

    def fit(self, p, y) -> "Calibrator":
        p, y = np.asarray(p, float), np.asarray(y, int)
        if self.method == "platt":
            self.model = LogisticRegression(C=1e6, max_iter=1000).fit(_logit(p).reshape(-1, 1), y)
        elif self.method == "isotonic":
            self.model = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip").fit(p, y)
        elif self.method != "none":
            raise ValueError(f"unknown calibration method {self.method!r}")
        return self

    def transform(self, p) -> np.ndarray:
        p = np.asarray(p, float)
        if self.method == "platt":
            return self.model.predict_proba(_logit(p).reshape(-1, 1))[:, 1]
        if self.method == "isotonic":
            return np.clip(self.model.predict(p), 0.0, 1.0)
        return p


def day_folds(days: Sequence, k: int) -> np.ndarray:
    """Fold number per row: k blocks of consecutive days."""
    u = np.array(sorted(set(days)))
    block = {d: i for i, part in enumerate(np.array_split(u, k)) for d in part}
    return np.array([block[d] for d in days])


def cross_fit(p, y, days, method: str, k: int = 4) -> np.ndarray:
    """Out-of-fold calibrated probabilities. A fold whose training part lacks a class falls back to
    the raw probability for that fold (and says so through the returned values being unchanged)."""
    p, y = np.asarray(p, float), np.asarray(y, int)
    folds = day_folds(list(days), k)
    out = p.copy()
    for f in np.unique(folds):
        tr, te = folds != f, folds == f
        if method == "none" or y[tr].min() == y[tr].max():
            continue
        out[te] = Calibrator(method).fit(p[tr], y[tr]).transform(p[te])
    return out


def choose_method(p, y, days, k: int = 4) -> Tuple[str, Dict[str, float]]:
    """Cross-validated Brier score per method; the lowest wins (ties go to the simpler method)."""
    scores = {m: metrics.brier(y, cross_fit(p, y, days, m, k)) for m in METHODS}
    best = min(METHODS, key=lambda m: (round(scores[m], 6), METHODS.index(m)))
    return best, scores
