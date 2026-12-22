"""Stage B logistic regression (§8): interpretable, same features and splits as every other model.

  median imputation (+ a missing flag for features with gaps) -> standardise -> L2 logistic regression
  with balanced class weights (never resampling, so the splits stay untouched).

The regularisation strength C is chosen by spatial block cross-validation on the training season
(blocks = H3 resolution-7 parents, so neighbouring cells never sit on both sides of a fold). The
decision threshold is chosen on the development season (§9.4). Feature sets: "weather" (forecast,
antecedent rain and missingness) and "all" (+ terrain and built environment) give the RQ3 comparison.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ground.evaluation import metrics
from ground.features.table import SPEC

EMB_FEATURES = [f"emb_pc{i}" for i in range(1, 6)]   # AlphaEarth components, added by model_frame (D-027)
_ALL = ("wx", "ante", "miss", "phy", "built")
FEATURE_SETS = {
    "weather": ("wx", "ante", "miss"),
    "all": _ALL,
    "all_emb": _ALL + ("emb",),                      # RQ3: does the embedding add anything?
    # leave-one-group-out ablation on the full set (D-038); "miss" stays with the group it describes
    **{f"no_{g}": tuple(x for x in _ALL + ("emb",) if x != g) for g in ("wx", "ante", "phy", "built")},
}
C_GRID = (0.01, 0.1, 1.0, 10.0)


@dataclass
class LogRegModel:
    hazard: str
    feature_set: str
    features: List[str]
    dropped: Dict[str, str]
    C: float
    cv_scores: Dict[float, float]
    pipeline: Pipeline
    threshold: float = 0.5
    notes: List[str] = field(default_factory=list)

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        return self.pipeline.predict_proba(df[self.features].astype(float))[:, 1]

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        return (self.predict_proba(df) >= self.threshold).astype(int)

    def coefficients(self) -> pd.DataFrame:
        """Standardised coefficients next to the monotonic direction in feature_spec.json. A sign
        against the spec is not an error for an unconstrained model, but it is worth a look."""
        lr: LogisticRegression = self.pipeline.named_steps["model"]
        names = list(self.features)
        imp: SimpleImputer = self.pipeline.named_steps["impute"]
        if imp.add_indicator and imp.indicator_ is not None:
            names += [f"missing:{self.features[i]}" for i in imp.indicator_.features_]
        spec = {f.name: f.monotone[self.hazard] for f in SPEC}
        out = pd.DataFrame({"feature": names, "coef": lr.coef_[0]})
        out["expected_sign"] = out.feature.map(spec).fillna(0).astype(int)
        out["sign_matches"] = np.where(out.expected_sign == 0, None, np.sign(out.coef) == out.expected_sign)
        return out.reindex(out.coef.abs().sort_values(ascending=False).index).reset_index(drop=True)


def select_features(train: pd.DataFrame, feature_set: str) -> tuple:
    groups = FEATURE_SETS[feature_set]
    wanted = [f.name for f in SPEC if f.group in groups]
    if "emb" in groups:
        wanted += [c for c in EMB_FEATURES if c in train.columns]
    keep, dropped = [], {}
    for c in wanted:
        s = train[c]
        if s.isna().all():
            dropped[c] = "no values in train"
        elif s.nunique(dropna=True) <= 1:
            dropped[c] = "constant in train"
        else:
            keep.append(c)
    return keep, dropped


def make_pipeline(C: float, seed: int = 0) -> Pipeline:
    return Pipeline([
        ("impute", SimpleImputer(strategy="median", add_indicator=True)),
        ("scale", StandardScaler()),
        ("model", LogisticRegression(C=C, class_weight="balanced", max_iter=2000, random_state=seed)),
    ])


def choose_C(X: pd.DataFrame, y: np.ndarray, blocks: pd.Series, grid: Sequence[float] = C_GRID,
             n_splits: int = 5) -> Dict[float, float]:
    """Mean PR-AUC over spatial block folds. Folds without a positive in the held-out part are skipped."""
    k = min(n_splits, blocks.nunique())
    if k < 2:
        return {}
    scores: Dict[float, List[float]] = {c: [] for c in grid}
    for tr, te in GroupKFold(n_splits=k).split(X, y, groups=blocks):
        if y[te].sum() == 0 or y[tr].sum() == 0 or y[tr].sum() == len(tr):
            continue
        for c in grid:
            p = make_pipeline(c).fit(X.iloc[tr], y[tr]).predict_proba(X.iloc[te])[:, 1]
            scores[c].append(metrics.average_precision(y[te], p))
    return {c: float(np.mean(v)) for c, v in scores.items() if v}


def fit(train: pd.DataFrame, hazard: str = "flood", feature_set: str = "all") -> LogRegModel:
    if (train.split != "train").any():
        raise ValueError("the model is fitted on the training split only")
    known = train[train.label.notna()]
    y = known.label.astype(int).to_numpy()
    if y.sum() == 0 or y.sum() == len(y):
        raise ValueError(f"need both positive and negative known {hazard} labels in train "
                         f"(have {int(y.sum())} positive, {int((y == 0).sum())} negative)")
    feats, dropped = select_features(known, feature_set)
    X = known[feats].astype(float)
    cv = choose_C(X, y, known.cv_block)
    notes = []
    if cv:
        C = max(cv, key=cv.get)
    else:
        C = 1.0
        notes.append("too few blocks with positives for spatial CV; C = 1.0")
    pipe = make_pipeline(C).fit(X, y)
    return LogRegModel(hazard, feature_set, feats, dropped, C, cv, pipe, notes=notes)


def choose_threshold(model: LogRegModel, dev: pd.DataFrame, objective: str = "f1") -> float:
    """§9.4: the operating threshold comes from the development season, never the hold-out."""
    known = dev[dev.label.notna()]
    if known.empty or known.label.astype(int).sum() == 0:
        return 0.5
    y = known.label.astype(int).to_numpy()
    p = model.predict_proba(known)
    best, best_t = -np.inf, 0.5
    for t in np.unique(p):
        s = metrics.binary_scores(y, p >= t)[objective]
        if not np.isnan(s) and s > best:
            best, best_t = s, float(t)
    return best_t


def evaluate(model: LogRegModel, df: pd.DataFrame, rainy_window_mm: Optional[float] = None) -> pd.DataFrame:
    p = pd.Series(model.predict_proba(df), index=df.index)
    yhat = (p >= model.threshold).astype(int)
    rows = [{"stratum": "all known windows", **metrics.evaluate(df.label, yhat, p, p)}]
    if rainy_window_mm is not None and "observed_rain_mm" in df:
        rainy = df.observed_rain_mm >= rainy_window_mm
        rows.append({"stratum": f"rainy windows (>= {rainy_window_mm:g} mm)",
                     **metrics.evaluate(df.label[rainy], yhat[rainy], p[rainy], p[rainy])})
    return pd.DataFrame(rows)
