"""Weak supervision for flood labels (slides: Snorkel label model; D-029). Labels only.

Labelling functions (LFs) vote 1 (flood), 0 (no flood) or abstain (-1) on each cell-window, using
only label-side information: observed window rain (IMERG Final, Late as fallback), static terrain
and built surface, and accepted evidence. Forecasts are never used, so the model is not graded on
its own inputs. A label model in the data-programming form behind Snorkel (Ratner et al. 2016;
conditionally independent LFs) learns each LF's accuracy by EM, without any ground truth, and
returns P(flood) per cell-window.

What the labels mean: "rain and ground conditions the rules associate with flooding", not a
verified flood. Accepted evidence always overrides the label model. Terrain and rain thresholds are
fixed in configs/experiment.yaml before any model is scored; terrain cut-offs come from the
training split only.

Known limits: the LFs share observed rain, so they are correlated and the label model is
over-confident; with no evidence positives nothing anchors which rules are right; observed rain
from IMERG is a 10 km average and misses very local storms.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

ABSTAIN = -1


@dataclass(frozen=True)
class WeakConfig:
    dry_mm: float           # below this: no flood (the protocol's dry window)
    heavy_mm: float         # heavy rain (ETCCDI R20mm, D-024)
    extreme_mm: float       # extreme rain on its own (ETCCDI-style R50mm)
    low_ground_q: float     # share of low-HAND land at or above this training quantile = low ground
    paved_q: float          # impervious share at or above this training quantile = heavily paved
    high_ground_q: float    # median HAND at or above this training quantile = high ground
    hard_threshold: float = 0.5
    class_prior: Optional[float] = 0.5
    max_iter: int = 200


def cutoffs(train_cells: pd.DataFrame, cfg: WeakConfig) -> Dict[str, float]:
    """Terrain and paving cut-offs from training rows only (one row per cell)."""
    c = train_cells.drop_duplicates("cell_id")
    return {"low_hand_frac": float(c.phy_low_hand_frac.quantile(cfg.low_ground_q)),
            "impervious": float(c.built_impervious_frac.quantile(cfg.paved_q)),
            "hand_median": float(c.phy_hand_median.quantile(cfg.high_ground_q))}


LF_NAMES = ["lf_dry", "lf_light_rain", "lf_heavy_low_ground", "lf_heavy_paved", "lf_extreme_rain",
            "lf_heavy_high_ground", "lf_evidence"]


def votes(df: pd.DataFrame, cfg: WeakConfig, cut: Dict[str, float]) -> pd.DataFrame:
    """One column per LF with 1, 0 or -1. df needs observed_rain_mm, the static columns and protocol_label."""
    r = pd.to_numeric(df.observed_rain_mm, errors="coerce")
    known = r.notna()
    low = df.phy_low_hand_frac >= cut["low_hand_frac"]
    paved = df.built_impervious_frac >= cut["impervious"]
    high = (df.phy_hand_median >= cut["hand_median"]) & ~low
    heavy = known & (r >= cfg.heavy_mm)

    def lf(cond, val):
        return np.where(np.asarray(cond, dtype=bool), val, ABSTAIN)

    pl = pd.to_numeric(df.protocol_label, errors="coerce").astype(float)
    ev_pos = (pl == 1).to_numpy()                       # protocol positives come only from accepted evidence
    return pd.DataFrame({
        "lf_dry": lf(known & (r < cfg.dry_mm), 0),
        "lf_light_rain": lf(known & (r >= cfg.dry_mm) & (r < cfg.heavy_mm), 0),
        "lf_heavy_low_ground": lf(heavy & low, 1),
        "lf_heavy_paved": lf(heavy & paved, 1),
        "lf_extreme_rain": lf(known & (r >= cfg.extreme_mm), 1),
        "lf_heavy_high_ground": lf(heavy & high & (r < cfg.extreme_mm), 0),
        "lf_evidence": lf(ev_pos, 1),
    }, index=df.index).astype(int)


def _theta(alpha: np.ndarray) -> np.ndarray:
    """theta[j, y, k]: likelihood of LF j's output k (0, 1, abstain = 2) under class y, in the data
    programming model (Ratner et al. 2016): a vote is right with probability alpha_j whichever class
    it names; abstaining is equally likely under both classes, so it carries no information."""
    t = np.ones((len(alpha), 2, 3))
    for y in (0, 1):
        t[:, y, y] = alpha
        t[:, y, 1 - y] = 1 - alpha
    return t


def _loglik(L: np.ndarray, theta: np.ndarray) -> np.ndarray:
    """n x 2 log-likelihoods of the votes under each class."""
    k = np.where(L == ABSTAIN, 2, L)
    out = np.zeros((L.shape[0], 2))
    for j in range(L.shape[1]):
        out += np.log(theta[j][:, k[:, j]]).T
    return out


def fit_label_model(L: np.ndarray, max_iter: int = 200, tol: float = 1e-6,
                    alpha_bounds: Tuple[float, float] = (0.55, 0.99),
                    class_prior: Optional[float] = None) -> Dict[str, np.ndarray]:
    """EM for the class prior and each LF's accuracy alpha_j = P(y = vote | LF votes). Accuracies are
    kept above chance (as Snorkel assumes), which fixes which class is "flood" even when every LF
    only ever votes one way. L: n x m in {-1, 0, 1}.
    class_prior: fixed P(flood) (Snorkel's class_balance). One-sided LFs that never disagree cannot
    identify the prior, so EM drives it to 0 or 1; fix it unless the LFs conflict often."""
    n, m = L.shape
    voted = L != ABSTAIN
    s = np.where(voted, L, 0).sum(1)
    c = voted.sum(1)
    p = np.where(c > 0, (s + 0.5) / (c + 1.0), 0.5)        # start from the smoothed majority vote
    alpha = np.full(m, 0.8)
    prior = 0.5 if class_prior is None else float(class_prior)
    for _ in range(max_iter):
        if class_prior is None:
            prior = float(np.clip(p.mean(), 1e-4, 1 - 1e-4))
        for j in range(m):
            v = voted[:, j]
            if not v.any():
                alpha[j] = alpha_bounds[0]
                continue
            agree = np.where(L[v, j] == 1, p[v], 1 - p[v])
            alpha[j] = np.clip((agree.sum() + 1) / (v.sum() + 2), *alpha_bounds)
        ll = _loglik(L, _theta(alpha)) + np.log([1 - prior, prior])
        new = 1 / (1 + np.exp(ll[:, 0] - ll[:, 1]))
        delta = float(np.abs(new - p).max())
        p = new
        if delta < tol:
            break
    theta = _theta(alpha)
    return {"prior": np.array(prior), "alpha": alpha.copy(), "theta": theta,
            "p": np.where(c > 0, p, np.nan)}


def apply(df: pd.DataFrame, cfg: WeakConfig, train_mask: pd.Series) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """df: protocol labels joined to static features. Fits the label model on training rows only,
    scores every row, and returns (labels, LF summary). Evidence keeps its label; a row on which
    every LF abstains (no observed rain) stays unknown."""
    cut = cutoffs(df[train_mask], cfg)
    V = votes(df, cfg, cut)
    tm = np.asarray(train_mask, dtype=bool)
    # anchor the classes: flood is the class the rare one-sided "flood" LFs point to
    fit = fit_label_model(V.to_numpy()[tm], cfg.max_iter, class_prior=cfg.class_prior)
    theta, prior = fit["theta"], float(fit["prior"])
    L = V.to_numpy()
    ll = _loglik(L, theta) + np.log([1 - prior, prior])
    p = 1 / (1 + np.exp(ll[:, 0] - ll[:, 1]))
    p = np.where((L != ABSTAIN).any(1), p, np.nan)
    out = df.copy()
    out["label_prob"] = p
    hard = np.where(np.isnan(p), np.nan, (p >= cfg.hard_threshold).astype(float))
    pl = pd.to_numeric(df.protocol_label, errors="coerce").astype(float).to_numpy()
    basis = df.get("negative_basis", pd.Series(None, index=df.index)).fillna("").to_numpy()
    # evidence decides wherever it exists: positives, and negatives other than the rain-only dry window
    evid = (pl == 1) | ((pl == 0) & (basis != "dry_window"))
    out["label"] = np.where(evid, pl, hard)
    out["label_source"] = np.where(evid, "evidence", np.where(np.isnan(p), "none", "weak"))
    out.loc[evid, "label_prob"] = pl[evid]
    out = pd.concat([out, V], axis=1)
    summary = pd.DataFrame({
        "lf": list(V.columns),
        "votes_flood": [int((V[c] == 1).sum()) for c in V.columns],
        "votes_no_flood": [int((V[c] == 0).sum()) for c in V.columns],
        "coverage": [float((V[c] != ABSTAIN).mean()) for c in V.columns],
        "learnt_accuracy": fit["alpha"]})
    summary.attrs.update({"prior": prior, **{f"cut_{k}": v for k, v in cut.items()}})
    return out, summary


def config_from(raw: dict) -> WeakConfig:
    w = raw["labels"]["weak"]
    return WeakConfig(dry_mm=float(raw["labels"]["dry_window_mm"]), heavy_mm=float(w["heavy_mm"]),
                      extreme_mm=float(w["extreme_mm"]), low_ground_q=float(w["low_ground_quantile"]),
                      paved_q=float(w["paved_quantile"]), high_ground_q=float(w["high_ground_quantile"]),
                      hard_threshold=float(w.get("hard_threshold", 0.5)),
                      class_prior=None if w.get("class_prior") is None else float(w["class_prior"]))
