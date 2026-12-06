"""Stage A rule baseline (§8; Chapter 3.8.1 "fixed-threshold warnings").

  flood: positive if wx_fc_rain_window_sum >= X mm and phy_low_hand_frac >= Y
  heat:  positive if wx_fc_twb_max_window >= Z °C

Thresholds are chosen on training windows with known labels only (never development or hold-out)
by the objective in config (default F1, until the missed-flood cost ratio D-006 is agreed), and saved
with the fitting windows so check 3 (§9.2) can confirm nothing after the training cutoff was used.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from ground.evaluation import metrics

RULES: Dict[str, List[str]] = {
    "flood": ["wx_fc_rain_window_sum", "phy_low_hand_frac"],
    "heat": ["wx_fc_twb_max_window"],
}
SCORE = {"flood": "wx_fc_rain_window_sum", "heat": "wx_fc_twb_max_window"}   # ranks windows for PR-AUC


@dataclass
class RuleBaseline:
    hazard: str
    thresholds: Dict[str, float]
    objective: str = "f1"
    fit_rows: int = 0
    fit_positives: int = 0
    fit_score: float = float("nan")
    fit_window_end_max: Optional[str] = None
    notes: List[str] = field(default_factory=list)

    def predict(self, df: pd.DataFrame) -> pd.Series:
        hit = pd.Series(True, index=df.index)
        for col, thr in self.thresholds.items():
            hit &= df[col].ge(thr).fillna(False)           # missing input never raises a warning
        return hit.astype(int)

    def to_dict(self) -> dict:
        return asdict(self)


def _candidates(values: pd.Series, n: int = 100) -> np.ndarray:
    """A ">= t" rule only changes where t passes a positive window's value, so those values are
    the only thresholds worth trying (thinned to n quantiles when there are many)."""
    v = np.unique(values.dropna())
    if v.size == 0:
        return np.array([np.inf])
    return v if v.size <= n else np.unique(np.quantile(v, np.linspace(0, 1, n)))


def fit(train: pd.DataFrame, hazard: str, objective: str = "f1") -> RuleBaseline:
    """Grid search over each rule variable's values in positive training windows (known labels only)."""
    if hazard not in RULES:
        raise ValueError(f"hazard must be one of {sorted(RULES)}")
    if (train.split != "train").any():
        raise ValueError("the baseline is fitted on the training split only")
    known = train[train.label.notna()]
    if known.label.astype(int).sum() == 0:
        raise ValueError(f"no known positive {hazard} labels in train: the threshold can't be chosen")
    cols = RULES[hazard]
    y = known.label.astype(int).to_numpy()
    positives = known[known.label.astype(int) == 1]
    grids = [_candidates(positives[c]) for c in cols]
    best, best_thr = -np.inf, None
    for combo in np.array(np.meshgrid(*grids)).T.reshape(-1, len(cols)):
        hit = np.ones(len(known), bool)
        for c, t in zip(cols, combo):
            hit &= known[c].ge(t).fillna(False).to_numpy()
        s = metrics.binary_scores(y, hit)[objective]
        if not np.isnan(s) and s > best:
            best, best_thr = s, combo
    return RuleBaseline(hazard, {c: float(t) for c, t in zip(cols, best_thr)}, objective,
                        fit_rows=len(known), fit_positives=int(y.sum()), fit_score=float(best),
                        fit_window_end_max=str(known.window_end.max()))


def evaluate(model: RuleBaseline, df: pd.DataFrame, rainy_window_mm: Optional[float] = None) -> pd.DataFrame:
    """Scores on all known windows and, for flood, on rainy windows only (§9.4)."""
    yhat = model.predict(df)
    score = df[SCORE[model.hazard]]
    rows = [{"stratum": "all known windows", **metrics.evaluate(df.label, yhat, score)}]
    if model.hazard == "flood":
        if rainy_window_mm is None or "observed_rain_mm" not in df:
            rows.append({"stratum": "rainy windows", "note": "rainy_window_mm not set or no observed rain"})
        else:
            rainy = df.observed_rain_mm >= rainy_window_mm
            rows.append({"stratum": f"rainy windows (>= {rainy_window_mm:g} mm)",
                         **metrics.evaluate(df.label[rainy], yhat[rainy], score[rainy])})
    return pd.DataFrame(rows)
