"""Stacked model (Chapter 3.4; Wolpert, 1992): monotonic LightGBM + GNN, combined by a logistic
regression meta-learner trained on out-of-fold predictions.

Out-of-fold means every base prediction the meta-learner learns from came from a base model that never
saw that day. Folds are blocks of consecutive training days (the GNN needs every cell of a day
together, so spatial folds don't fit it), with a buffer of days left out on each side of the held-out
block because neighbouring days share weather.

The meta-learner works on log-odds: p = sigmoid(c0 + c1·logit(p_lgbm) + c2·logit(p_gnn)). A base model
that earns a negative weight is making the combination worse, so it is dropped and the meta-learner
refitted with the other one. The GNN is not monotonic, so the stack can break a physics constraint
where LightGBM wouldn't; how often is measured and reported, never hidden.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from ground.evaluation import metrics
from ground.models import gnn as gnn_mod
from ground.models import lgbm as lgbm_mod

EPS = 1e-6
BASES = ("lgbm", "gnn")


def _logit(p):
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    return np.log(p / (1 - p))


def time_folds(days: Sequence[pd.Timestamp], k: int = 5, buffer_days: int = 3) -> List[Tuple[list, list]]:
    """(fit days, held-out days) per fold: contiguous held-out blocks; days within buffer_days of a
    held-out block are left out of that fold's fitting."""
    days = sorted(pd.Timestamp(d) for d in days)
    blocks = np.array_split(np.arange(len(days)), k)
    out = []
    for b in blocks:
        if len(b) == 0:
            continue
        lo, hi = days[b[0]], days[b[-1]]
        held = [days[i] for i in b]
        gap = pd.Timedelta(days=buffer_days)
        fit_days = [d for d in days if d < lo - gap or d > hi + gap]
        out.append((fit_days, held))
    return out


def oof_predictions(train: pd.DataFrame, Ad: np.ndarray, Ar: np.ndarray, cell_ids: Sequence[str],
                    hazard: str, feature_set: str, lgbm_params: Dict, k: int = 5,
                    buffer_days: int = 3) -> pd.DataFrame:
    """p_lgbm and p_gnn for every training row, each from base models fitted without its fold.
    Rows of a fold whose fitting part lacks a class get NaN (and are left out of the meta fit)."""
    out = pd.DataFrame(index=train.index, columns=["p_lgbm", "p_gnn", "fold"], dtype=float)
    for f, (fit_days, held) in enumerate(time_folds(train.issue_time.unique(), k, buffer_days)):
        fit_part = train[train.issue_time.isin(fit_days)]
        held_part = train[train.issue_time.isin(held)]
        out.loc[held_part.index, "fold"] = f
        y = fit_part.label.dropna().astype(int)
        if y.sum() == 0 or y.sum() == len(y):
            continue
        lm = lgbm_mod.fit(fit_part, hazard, feature_set, params=lgbm_params)
        gm = gnn_mod.fit(fit_part, Ad, Ar, cell_ids, hazard, feature_set)
        out.loc[held_part.index, "p_lgbm"] = lm.predict_proba(held_part)
        out.loc[held_part.index, "p_gnn"] = gm.predict_proba(held_part)
    return out


@dataclass
class Meta:
    bases: List[str]
    coef: List[float]
    intercept: float
    dropped: List[str] = field(default_factory=list)

    def combine(self, preds: Dict[str, np.ndarray]) -> np.ndarray:
        z = self.intercept + sum(c * _logit(preds[b]) for b, c in zip(self.bases, self.coef))
        return 1.0 / (1.0 + np.exp(-z))


def fit_meta(oof: pd.DataFrame, label: pd.Series) -> Meta:
    """Class-weighted logistic regression on the base log-odds; negative weights are dropped."""
    ok = label.notna() & oof.p_lgbm.notna() & oof.p_gnn.notna()
    y = label[ok].astype(int).to_numpy()
    if y.sum() == 0 or y.sum() == len(y):
        raise ValueError("out-of-fold predictions don't cover both classes; can't fit the meta-learner")
    bases, dropped = list(BASES), []
    while True:
        X = np.column_stack([_logit(oof.loc[ok, f"p_{b}"]) for b in bases])
        lr = LogisticRegression(class_weight="balanced", max_iter=1000).fit(X, y)
        neg = [b for b, c in zip(bases, lr.coef_[0]) if c < 0]
        if not neg or len(bases) == 1:
            return Meta(bases, [float(c) for c in lr.coef_[0]], float(lr.intercept_[0]), dropped)
        worst = min(zip(lr.coef_[0], bases))[1]
        bases.remove(worst)
        dropped.append(worst)


@dataclass
class StackModel:
    hazard: str
    feature_set: str
    lgbm: lgbm_mod.LGBMModel
    gnn: gnn_mod.GNNModel
    meta: Meta
    oof_scores: Dict[str, float]
    threshold: float = 0.5
    # training-season out-of-fold stack probabilities (cell_id, window_start, issue_time, label, p);
    # a calibration pool when development has too few cases of a class (D-028)
    oof: Optional[pd.DataFrame] = None

    def base_predictions(self, df: pd.DataFrame) -> Dict[str, np.ndarray]:
        return {"lgbm": self.lgbm.predict_proba(df), "gnn": self.gnn.predict_proba(df)}

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        return self.meta.combine(self.base_predictions(df))


def fit(train: pd.DataFrame, Ad: np.ndarray, Ar: np.ndarray, cell_ids: Sequence[str], hazard: str = "flood",
        feature_set: str = "all", k: int = 5) -> StackModel:
    """Base models on the full training season (LightGBM's settings by its own spatial CV), the
    meta-learner on out-of-fold predictions from time folds of the same season."""
    lm = lgbm_mod.fit(train, hazard, feature_set)
    gm = gnn_mod.fit(train, Ad, Ar, cell_ids, hazard, feature_set)
    oof = oof_predictions(train, Ad, Ar, cell_ids, hazard, feature_set, lm.params, k)
    meta = fit_meta(oof, train.label)
    ok = train.label.notna() & oof.p_lgbm.notna()
    y = train.label[ok].astype(int).to_numpy()
    scores = {f"oof_pr_auc_{b}": metrics.average_precision(y, oof.loc[ok, f"p_{b}"].astype(float)) for b in BASES}
    scores["oof_pr_auc_stack"] = metrics.average_precision(
        y, meta.combine({b: oof.loc[ok, f"p_{b}"].astype(float).to_numpy() for b in BASES}))
    scores["oof_rows"] = int(ok.sum())
    keep = [c for c in ("cell_id", "window_start", "issue_time", "label") if c in train]
    pooled = train.loc[ok, keep].copy()
    pooled["p"] = meta.combine({b: oof.loc[ok, f"p_{b}"].astype(float).to_numpy() for b in BASES})
    return StackModel(hazard, feature_set, lm, gm, meta, scores, oof=pooled.reset_index(drop=True))


def choose_threshold(model: StackModel, dev: pd.DataFrame, objective: str = "f1") -> float:
    return gnn_mod.choose_threshold(model, dev, objective)        # same rule; works on any predict_proba


def monotone_violations(model: StackModel, df: pd.DataFrame, n_days: int = 20, seed: int = 0) -> Dict[str, int]:
    """Raise one constrained feature for every cell of sampled days and count cell-days whose stacked
    probability fell (for a +1 feature) or rose (for a -1 feature). Whole days are bumped because the
    GNN reads neighbours."""
    days = pd.Series(df.issue_time.unique()).sample(min(n_days, df.issue_time.nunique()), random_state=seed)
    part = df[df.issue_time.isin(days)]
    out = {}
    for f, sign in zip(model.lgbm.features, model.lgbm.monotone):
        if sign == 0:
            continue
        step = float(np.nanstd(df[f])) or 1.0
        bumped = part.assign(**{f: part[f].fillna(np.nanmedian(df[f])) + step})
        base_f = model.predict_proba(part.assign(**{f: part[f].fillna(np.nanmedian(df[f]))}))
        out[f] = int((((model.predict_proba(bumped) - base_f) * sign) < -1e-9).sum())
    return out


def evaluate(model: StackModel, df: pd.DataFrame, rainy_window_mm: Optional[float] = None) -> pd.DataFrame:
    p = pd.Series(model.predict_proba(df), index=df.index)
    yhat = (p >= model.threshold).astype(int)
    rows = [{"stratum": "all known windows", **metrics.evaluate(df.label, yhat, p, p)}]
    if rainy_window_mm is not None and "observed_rain_mm" in df:
        rainy = df.observed_rain_mm >= rainy_window_mm
        rows.append({"stratum": f"rainy windows (>= {rainy_window_mm:g} mm)",
                     **metrics.evaluate(df.label[rainy], yhat[rainy], p[rainy], p[rainy])})
    return pd.DataFrame(rows)
