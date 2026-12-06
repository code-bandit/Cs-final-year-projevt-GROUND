"""Stage B monotonic LightGBM (§8; Chapter 3.4): the physics constraints are hard limits on the model.

  flood: risk can only rise with forecast rain, antecedent rain, the low-HAND share and impervious
         surface, and only fall as HAND (p10) and slope rise
  heat:  risk can only rise with forecast wet-bulb and maximum temperature

The directions come from feature_spec.json, so the logistic regression, this model and the spec can't
drift apart. Missing values go to LightGBM as NaN (it learns which way they go); there is no imputation.
Class imbalance is handled by weighting (scale_pos_weight = negatives / positives), never by
resampling. Tree settings are chosen by spatial block cross-validation on the training season; the
decision threshold on the development season, as for every model (§9.4).
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold

from ground.evaluation import metrics
from ground.features.table import SPEC
from ground.models.logreg import FEATURE_SETS, choose_threshold, select_features  # noqa: F401 (re-exported)

GRID = {"n_estimators": (150, 400), "num_leaves": (7, 15)}
BASE = dict(learning_rate=0.05, min_child_samples=20, subsample=0.8, subsample_freq=1, colsample_bytree=0.8,
            reg_lambda=1.0, verbose=-1)


def monotone_vector(features: Sequence[str], hazard: str) -> List[int]:
    spec = {f.name: f.monotone[hazard] for f in SPEC}
    return [int(spec.get(c, 0)) for c in features]


def make_model(params: Dict, monotone: Sequence[int], pos_weight: float, seed: int = 0) -> lgb.LGBMClassifier:
    return lgb.LGBMClassifier(**BASE, **params, monotone_constraints=list(monotone),
                              monotone_constraints_method="advanced", scale_pos_weight=pos_weight,
                              random_state=seed, n_jobs=1)


@dataclass
class LGBMModel:
    hazard: str
    feature_set: str
    features: List[str]
    dropped: Dict[str, str]
    monotone: List[int]
    params: Dict
    cv_scores: Dict[str, float]
    model: lgb.LGBMClassifier
    threshold: float = 0.5
    notes: List[str] = field(default_factory=list)

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        return self.model.predict_proba(df[self.features].astype(float))[:, 1]

    def importance(self) -> pd.DataFrame:
        gain = self.model.booster_.feature_importance(importance_type="gain")
        out = pd.DataFrame({"feature": self.features, "gain": gain, "monotone": self.monotone})
        out["gain_share"] = out.gain / out.gain.sum() if out.gain.sum() else 0.0
        return out.sort_values("gain", ascending=False).reset_index(drop=True)


def _cv(X: pd.DataFrame, y: np.ndarray, blocks: pd.Series, monotone: Sequence[int], pos_weight: float,
        n_splits: int = 5) -> Dict[Tuple, float]:
    k = min(n_splits, blocks.nunique())
    if k < 2:
        return {}
    combos = list(itertools.product(*GRID.values()))
    scores: Dict[Tuple, List[float]] = {c: [] for c in combos}
    for tr, te in GroupKFold(n_splits=k).split(X, y, groups=blocks):
        if y[te].sum() == 0 or y[tr].sum() == 0 or y[tr].sum() == len(tr):
            continue
        for c in combos:
            m = make_model(dict(zip(GRID, c)), monotone, pos_weight).fit(X.iloc[tr], y[tr])
            scores[c].append(metrics.average_precision(y[te], m.predict_proba(X.iloc[te])[:, 1]))
    return {c: float(np.mean(v)) for c, v in scores.items() if v}


def fit(train: pd.DataFrame, hazard: str = "flood", feature_set: str = "all",
        params: Optional[Dict] = None) -> LGBMModel:
    """`params` skips the cross-validation and uses the given tree settings (the stack refits the
    model on each time fold with the settings chosen once on the full training season)."""
    if (train.split != "train").any():
        raise ValueError("the model is fitted on the training split only")
    known = train[train.label.notna()]
    y = known.label.astype(int).to_numpy()
    if y.sum() == 0 or y.sum() == len(y):
        raise ValueError(f"need both positive and negative known {hazard} labels in train "
                         f"(have {int(y.sum())} positive, {int((y == 0).sum())} negative)")
    feats, dropped = select_features(known, feature_set)
    X = known[feats].astype(float)
    mono = monotone_vector(feats, hazard)
    pos_weight = float((y == 0).sum() / y.sum())
    cv = {} if params is not None else _cv(X, y, known.cv_block, mono, pos_weight)
    notes = []
    if params is not None:
        best = tuple(params[k] for k in GRID)
    elif cv:
        best = max(cv, key=cv.get)
    else:
        best = tuple(v[0] for v in GRID.values())
        notes.append("too few blocks with positives for spatial CV; default tree settings")
    params = dict(zip(GRID, best))
    model = make_model(params, mono, pos_weight).fit(X, y)
    return LGBMModel(hazard, feature_set, feats, dropped, mono, params,
                     {"/".join(map(str, k)): v for k, v in cv.items()}, model, notes=notes)


def monotone_violations(m: LGBMModel, df: pd.DataFrame, n: int = 300, seed: int = 0) -> Dict[str, int]:
    """Push each constrained feature up by its spread on sample rows: a +1 feature may never lower
    the prediction, a -1 feature may never raise it. Counts rows that break that (should be 0)."""
    rows = df[m.features].dropna(how="all").sample(min(n, len(df)), random_state=seed).astype(float)
    out = {}
    for f, sign in zip(m.features, m.monotone):
        if sign == 0:
            continue
        step = float(np.nanstd(df[f])) or 1.0
        bumped = rows.copy()
        bumped[f] = bumped[f].fillna(np.nanmedian(df[f])) + step
        nanbase = m.predict_proba(rows.assign(**{f: rows[f].fillna(np.nanmedian(df[f]))}))
        diff = (m.predict_proba(bumped) - nanbase) * sign
        out[f] = int((diff < -1e-9).sum())
    return out


def evaluate(m: LGBMModel, df: pd.DataFrame, rainy_window_mm: Optional[float] = None) -> pd.DataFrame:
    p = pd.Series(m.predict_proba(df), index=df.index)
    yhat = (p >= m.threshold).astype(int)
    rows = [{"stratum": "all known windows", **metrics.evaluate(df.label, yhat, p, p)}]
    if rainy_window_mm is not None and "observed_rain_mm" in df:
        rainy = df.observed_rain_mm >= rainy_window_mm
        rows.append({"stratum": f"rainy windows (>= {rainy_window_mm:g} mm)",
                     **metrics.evaluate(df.label[rainy], yhat[rainy], p[rainy], p[rainy])})
    return pd.DataFrame(rows)
