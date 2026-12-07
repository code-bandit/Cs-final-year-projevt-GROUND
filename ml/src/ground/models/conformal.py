"""Class-conditional (Mondrian) split conformal prediction and warning levels (§8 Stage C; Chapter 3.5).

For a calibrated probability p of impact, the nonconformity score of class c is 1 - P(c), i.e. 1 - p for
"impact" and p for "no impact". For each class separately, q̂_c is the ⌈(n_c + 1)(1 − α)⌉-th smallest
score among calibration cases of that class, so the set contains the true class with probability at
least 1 − α **for that class**, provided calibration and test cases are exchangeable (they are not
exactly, across seasons, which is why coverage is measured again on the hold-out).

Floods are rare, so marginal coverage could be met while missing most floods; class-conditional
thresholds prevent that. A class with fewer than ⌈(1 − α)/α⌉ calibration cases (9 at α = 0.10) gets an
infinite threshold: it is in every set, coverage is met trivially and is reported as "not estimable".

Warning levels: {impact} → Warning, {impact, no impact} → Watch, {no impact} → No alert. An empty set
(possible with class-conditional thresholds) is shown as Watch, and the empty-set rate is reported.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Optional

import numpy as np
import pandas as pd
from scipy.stats import beta

LEVELS = ("Warning", "Watch", "No alert")


def min_count(alpha: float) -> int:
    return math.ceil((1 - alpha) / alpha)


def class_threshold(scores, alpha: float) -> float:
    """q̂ for one class; inf when there are too few cases for a finite threshold."""
    s = np.sort(np.asarray(scores, float))
    n = len(s)
    if n < min_count(alpha):
        return float("inf")
    k = math.ceil((n + 1) * (1 - alpha))
    return float(s[min(k, n) - 1])


@dataclass
class MondrianConformal:
    alpha: float = 0.10
    q: Dict[int, float] = field(default_factory=dict)
    n: Dict[int, int] = field(default_factory=dict)

    def fit(self, p_cal, y_cal) -> "MondrianConformal":
        p, y = np.asarray(p_cal, float), np.asarray(y_cal, int)
        for c in (0, 1):
            scores = 1 - p[y == 1] if c == 1 else p[y == 0]
            self.n[c] = int((y == c).sum())
            self.q[c] = class_threshold(scores, self.alpha)
        return self

    def estimable(self, c: int) -> bool:
        return math.isfinite(self.q[c])

    def sets(self, p) -> pd.DataFrame:
        p = np.asarray(p, float)
        return pd.DataFrame({"has_impact": (1 - p) <= self.q[1], "has_no_impact": p <= self.q[0]})

    def levels(self, p) -> pd.Series:
        s = self.sets(p)
        lvl = np.where(s.has_impact & ~s.has_no_impact, "Warning",
                       np.where(~s.has_impact & s.has_no_impact, "No alert", "Watch"))
        return pd.Series(lvl, index=s.index)


def clopper_pearson(k: int, n: int, conf: float = 0.95):
    if n == 0:
        return float("nan"), float("nan")
    a = (1 - conf) / 2
    lo = 0.0 if k == 0 else beta.ppf(a, k, n - k + 1)
    hi = 1.0 if k == n else beta.ppf(1 - a, k + 1, n - k)
    return float(lo), float(hi)


def coverage(model: MondrianConformal, p, y) -> pd.DataFrame:
    """Per-class coverage with exact 95% intervals, set size and empty-set rate (§9.4, RQ4)."""
    p, y = np.asarray(p, float), np.asarray(y, int)
    s = model.sets(p)
    size = s.has_impact.astype(int) + s.has_no_impact.astype(int)
    rows = []
    for c, name, col in ((1, "impact", "has_impact"), (0, "no impact", "has_no_impact")):
        m = y == c
        k, n = int(s[col][m].sum()), int(m.sum())
        lo, hi = clopper_pearson(k, n)
        rows.append({"class": name, "cases": n, "covered": k, "coverage": k / n if n else float("nan"),
                     "ci_low": lo, "ci_high": hi, "target": 1 - model.alpha,
                     "estimable": "yes" if model.estimable(c) else f"no (< {min_count(model.alpha)} calibration cases)"})
    out = pd.DataFrame(rows)
    out.attrs.update(mean_set_size=float(size.mean()) if len(size) else float("nan"),
                     empty_set_rate=float((size == 0).mean()) if len(size) else float("nan"))
    return out
