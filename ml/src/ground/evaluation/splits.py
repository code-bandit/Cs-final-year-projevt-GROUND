"""Temporal splits with gaps and a hold-out lock (§9.1, D-005).

A window belongs to a split only if it lies entirely inside it. Windows in a gap, or crossing a
boundary, belong to no split and are never evaluated.
"""
from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional, Tuple

import pandas as pd

from ground.config import SplitConfig

HOLDOUT_ENV = "GROUND_HOLDOUT_UNLOCK"
HOLDOUT_PHRASE = "evaluation-protocol-frozen"
NAMES = ("train", "development", "holdout")


class HoldoutLocked(RuntimeError):
    pass


def bounds(r: Tuple[date, date]) -> Tuple[pd.Timestamp, pd.Timestamp]:
    """Inclusive date range -> [start, end) UTC timestamps."""
    start = datetime.combine(r[0], time(), tzinfo=timezone.utc)
    end = datetime.combine(r[1] + timedelta(days=1), time(), tzinfo=timezone.utc)
    return pd.Timestamp(start), pd.Timestamp(end)


def assign(df: pd.DataFrame, cfg: SplitConfig) -> pd.Series:
    """Split name per row (needs window_start and window_end), or None."""
    out = pd.Series([None] * len(df), index=df.index, dtype=object)
    for name in NAMES:
        s, e = bounds(getattr(cfg, name))
        inside = (df.window_start >= s) & (df.window_end <= e)
        out[inside] = name
    return out


def train_cutoff(cfg: SplitConfig) -> pd.Timestamp:
    """No window used to fit a model or the label model may end after this (§9.2 check 3)."""
    return bounds(cfg.train)[1]


def select(df: pd.DataFrame, name: str, cfg: SplitConfig, allow_holdout: bool = False) -> pd.DataFrame:
    if name not in NAMES:
        raise ValueError(f"unknown split {name!r}")
    if name == "holdout":
        require_holdout_unlocked(cfg, allow_holdout)
    return df[assign(df, cfg) == name]


def require_holdout_unlocked(cfg: SplitConfig, allow_holdout: bool) -> None:
    """The hold-out is used once, after the protocol is frozen. Three separate switches must agree,
    so it can't be opened by accident from a notebook."""
    problems = []
    if not allow_holdout:
        problems.append("allow_holdout=False")
    if not cfg.frozen:
        problems.append("splits.frozen is false in experiment.yaml")
    if os.environ.get(HOLDOUT_ENV) != HOLDOUT_PHRASE:
        problems.append(f"{HOLDOUT_ENV} is not set to {HOLDOUT_PHRASE!r}")
    if problems:
        raise HoldoutLocked("hold-out is locked: " + "; ".join(problems))


def split_of(window_start: pd.Timestamp, window_end: pd.Timestamp, cfg: SplitConfig) -> Optional[str]:
    df = pd.DataFrame({"window_start": [window_start], "window_end": [window_end]})
    return assign(df, cfg).iloc[0]
