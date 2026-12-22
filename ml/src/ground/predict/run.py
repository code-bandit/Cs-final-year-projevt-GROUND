"""Daily prediction job (handbook §11.1): one issue time in, one run file out.

The run file is the contract with the C# API (backend/Ground.Api/Domain/ImportService.cs), which loads
it in one transaction and skips predictions it already has, so re-running a day changes nothing.

Rules:
  - Freshness per source: the age of its newest input at issue time. A required source older than its
    maximum age (config predict.max_age_hours) makes every cell insufficient_data.
  - A source is required when the model uses its features (antecedent rain only matters to a model
    trained with ante_rain_*).
  - Fail safe: a cell whose required inputs are incomplete is insufficient_data. It never gets a
    category, a set or a draft warning, and it is shown as such, never hidden.
  - Otherwise the category comes from the conformal set on the calibrated probability:
    {impact} → high (Warning), {impact, no impact} or {} → review (Watch), {no impact} → low (No alert).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

CATEGORY = {"Warning": "high", "Watch": "review", "No alert": "low"}
SOURCE_OF_GROUP = {"wx": "forecast", "ante": "imerg-early"}


@dataclass
class Freshness:
    age_hours: Optional[float]
    max_hours: float
    required: bool

    @property
    def status(self) -> str:
        if self.age_hours is None or np.isnan(self.age_hours):
            return "missing"
        return "ok" if self.age_hours <= self.max_hours else "stale"

    def as_dict(self) -> Dict:
        return {"age_hours": None if self.age_hours is None or np.isnan(self.age_hours) else round(float(self.age_hours), 1),
                "max_hours": self.max_hours, "status": self.status, "required": self.required}


@dataclass
class RunSummary:
    issue_time: str
    model_version: str
    rows: int
    categories: Dict[str, int]
    freshness: Dict[str, Dict]
    errors: List[str] = field(default_factory=list)


def model_version(artifact: Path, name: str, feature_version: str) -> str:
    """Name + feature version + a fingerprint of the model file, so a retrained model never reuses an
    old version string."""
    digest = hashlib.sha256(Path(artifact).read_bytes()).hexdigest()[:8]
    return f"{name}-{feature_version}-{digest}"


def required_sources(features: List[str]) -> List[str]:
    from ground.features.table import SPEC

    group = {f.name: f.group for f in SPEC}
    return sorted({SOURCE_OF_GROUP[group[f]] for f in features if group.get(f) in SOURCE_OF_GROUP})


def freshness(day: pd.DataFrame, issue_time: pd.Timestamp, max_age: Dict[str, float],
              required: List[str], ante_available_at: Optional[pd.Timestamp] = None) -> Dict[str, Freshness]:
    """Age at issue time of the newest input from each source."""
    fc = day.max_available_at.max() if "max_available_at" in day else pd.NaT
    ages = {"forecast": (issue_time - fc) / pd.Timedelta(hours=1) if pd.notna(fc) else np.nan}
    if ante_available_at is not None and pd.notna(ante_available_at):
        ages["imerg-early"] = (issue_time - ante_available_at) / pd.Timedelta(hours=1)
    elif "imerg-early" in required:
        ages["imerg-early"] = np.nan
    return {s: Freshness(a, float(max_age.get(s, np.inf)), s in required) for s, a in ages.items()}


def _incomplete(day: pd.DataFrame, required: List[str]) -> pd.Series:
    bad = pd.Series(False, index=day.index)
    if "forecast" in required:
        bad |= day.miss_fc_hours.fillna(24) > 0
        if "miss_heat_hours" in day:
            bad |= day.miss_heat_hours.fillna(24) > 0
    if "imerg-early" in required:
        bad |= day.miss_ante_hours.fillna(72) > 0
    return bad


def predict_day(day: pd.DataFrame, model, conformal_bundle: Optional[Dict], fresh: Dict[str, Freshness],
                drivers: Optional[pd.Series] = None) -> pd.DataFrame:
    """Categories, sets and probabilities for one issue time (pure: no files, no network).

    day: model-table rows of one issue time. model: anything with predict_proba(df) and .features.
    conformal_bundle: {"calibrator", "conformal"} from the conformal step, or None (then no set and no
    calibrated probability: every usable cell is 'review', never a firm category)."""
    required = [s for s, f in fresh.items() if f.required]
    stale = [s for s in required if fresh[s].status != "ok"]
    score = np.asarray(model.predict_proba(day), float)
    insufficient = (_incomplete(day, required) | bool(stale)).to_numpy()
    n = len(day)
    if conformal_bundle is not None:
        p_cal = np.asarray(conformal_bundle["calibrator"].transform(score), float)
        sets = conformal_bundle["conformal"].sets(p_cal)
        levels = conformal_bundle["conformal"].levels(p_cal).to_numpy()
        cset = [[c for c, on in ((0, bool(no)), (1, bool(yes))) if on] for yes, no in zip(sets.has_impact, sets.has_no_impact)]
        cat = [CATEGORY[lv] for lv in levels]
    else:
        p_cal = np.full(n, np.nan)
        cset = [None] * n
        cat = ["review"] * n
    drv = [list(d) for d in drivers.reindex(day.index)] if drivers is not None else [[] for _ in range(n)]
    rows = []
    for i in range(n):
        bad = bool(insufficient[i])
        rows.append({
            "cell_id": day.cell_id.iloc[i], "score": float(score[i]),
            "probability": np.nan if bad else float(p_cal[i]),
            "conformal_set": None if bad else cset[i],
            "empty_set": (not bad) and cset[i] is not None and len(cset[i]) == 0,
            "risk_category": "insufficient_data" if bad else cat[i],
            "drivers": [] if bad else drv[i],
        })
    out = pd.DataFrame(rows, index=day.index)
    assert not ((out.risk_category == "high") & insufficient).any()      # the fail-safe, enforced
    return out


def run_file(issue_time: pd.Timestamp, window_hours: int, version: str, feature_version: str, grid_version: str,
             preds: pd.DataFrame, fresh: Dict[str, Freshness], cell_ids: List[str], hazard: str = "flood",
             area_names: Optional[Dict[str, str]] = None) -> Dict:
    """The JSON contract read by the C# ImportService."""
    fresh_d = {k: v.as_dict() for k, v in fresh.items()}

    def num(x):
        return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), 5)

    return {
        "hazard": hazard,
        "issue_time": issue_time.isoformat(),
        "window_start": issue_time.isoformat(),
        "window_end": (issue_time + pd.Timedelta(hours=window_hours)).isoformat(),
        "model_version": version, "feature_version": feature_version,
        "freshness": fresh_d,
        "cells": [{"cell_id": c, "grid_version": grid_version, "area_name": (area_names or {}).get(c)} for c in cell_ids],
        "predictions": [{
            "cell_id": r.cell_id, "score": num(r.score), "probability": num(r.probability),
            "conformal_set": r.conformal_set, "empty_set": bool(r.empty_set), "risk_category": r.risk_category,
            "drivers": list(r.drivers), "data_freshness": fresh_d,
        } for r in preds.itertuples()],
        "labels": [],
    }


def write(path: Path, payload: Dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, default=str), encoding="utf8")
