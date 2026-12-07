"""Metrics (§9.4). Always with counts: positives, negatives, unknowns and prevalence.

Unknown labels are excluded from every score and counted in every report. The metrics measure
agreement with the available labels, not real-world detection.
"""
from __future__ import annotations

from typing import Dict, Optional

import numpy as np
import pandas as pd


def counts(label: pd.Series) -> Dict[str, float]:
    lab = pd.Series(label).astype("Int64")
    pos, neg, unk = int((lab == 1).sum()), int((lab == 0).sum()), int(lab.isna().sum())
    return {"positives": pos, "negatives": neg, "unknowns": unk,
            "prevalence": pos / (pos + neg) if pos + neg else float("nan")}


def confusion(y: np.ndarray, yhat: np.ndarray) -> Dict[str, int]:
    y, yhat = np.asarray(y, bool), np.asarray(yhat, bool)
    return {"tp": int((y & yhat).sum()), "fp": int((~y & yhat).sum()),
            "fn": int((y & ~yhat).sum()), "tn": int((~y & ~yhat).sum())}


def _div(a: float, b: float) -> float:
    return a / b if b else float("nan")


def binary_scores(y, yhat) -> Dict[str, float]:
    c = confusion(y, yhat)
    tp, fp, fn = c["tp"], c["fp"], c["fn"]
    return {**c,
            "precision": _div(tp, tp + fp),
            "pod": _div(tp, tp + fn),                 # probability of detection = recall
            "far": _div(fp, tp + fp),                 # false-alarm ratio
            "csi": _div(tp, tp + fp + fn),            # critical success index
            "f1": _div(2 * tp, 2 * tp + fp + fn)}


def brier(y, p) -> float:
    y, p = np.asarray(y, float), np.asarray(p, float)
    return float(np.mean((p - y) ** 2)) if len(y) else float("nan")


def average_precision(y, score) -> float:
    """PR-AUC as average precision (step-wise, ties broken by grouping equal scores)."""
    y, s = np.asarray(y, bool), np.asarray(score, float)
    if y.sum() == 0:
        return float("nan")
    order = np.argsort(-s, kind="mergesort")
    y, s = y[order], s[order]
    last = np.r_[np.nonzero(np.diff(s))[0], len(s) - 1]      # end of each block of equal scores
    tp = np.cumsum(y)[last]
    k = last + 1
    precision, recall = tp / k, tp / y.sum()
    return float(np.sum(np.diff(np.r_[0.0, recall]) * precision))


def evaluate(label: pd.Series, yhat: pd.Series, score: Optional[pd.Series] = None,
             prob: Optional[pd.Series] = None) -> Dict[str, float]:
    """Scores on known labels only, plus counts. `score` gives PR-AUC; `prob` gives the Brier
    score (a 0/1 rule is its own probability)."""
    out = counts(label)
    known = pd.Series(label).astype("Int64").notna().to_numpy()
    y = pd.Series(label).astype("Int64").to_numpy()[known].astype(int)
    out.update(binary_scores(y, np.asarray(yhat)[known]))
    out["brier"] = brier(y, np.asarray(prob if prob is not None else yhat, float)[known])
    if score is not None:
        out["pr_auc"] = average_precision(y, np.asarray(score, float)[known])
        out["pr_auc_over_prevalence"] = _div(out["pr_auc"], out["prevalence"])
    return out


def reliability(y, p, bins: int = 10) -> pd.DataFrame:
    """Equal-width probability bins: count, mean predicted, observed frequency (RQ4 reliability diagram)."""
    y, p = np.asarray(y, float), np.asarray(p, float)
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    rows = []
    for b in range(bins):
        m = idx == b
        rows.append({"bin": f"{edges[b]:.1f}–{edges[b + 1]:.1f}", "count": int(m.sum()),
                     "mean_predicted": float(p[m].mean()) if m.any() else float("nan"),
                     "observed": float(y[m].mean()) if m.any() else float("nan")})
    return pd.DataFrame(rows)


def ece(y, p, bins: int = 10) -> float:
    """Expected calibration error: bin-size-weighted gap between predicted and observed (Guo et al., 2017)."""
    r = reliability(y, p, bins)
    r = r[r["count"] > 0]
    n = r["count"].sum()
    return float((r["count"] / n * (r.mean_predicted - r.observed).abs()).sum()) if n else float("nan")
