"""No-hindsight checks (§9.2). Any failure blocks the run.

Each check returns a list of failure messages; run_all raises LeakageError with all of them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Set

import pandas as pd

from ground.config import SplitConfig
from ground.evaluation import splits

FORBIDDEN_WEATHER_SOURCES = {"historical_stitched", "open-meteo-historical-forecast", "reanalysis", "era5"}
FORBIDDEN_FEATURE_RAIN_PRODUCTS = {"imerg-final"}
PROVENANCE_COLUMNS = ("model_version", "feature_version", "split")


class LeakageError(AssertionError):
    pass


def available_at(df: pd.DataFrame) -> List[str]:
    """1. Every dynamic input was available at issue time."""
    if "max_available_at" not in df:
        return ["no max_available_at column: feature timing can't be checked"]
    missing = df.max_available_at.isna()
    late = df.max_available_at > df.issue_time
    msgs = []
    if missing.any():
        msgs.append(f"{int(missing.sum())} rows have no max_available_at")
    if late.any():
        worst = (df.max_available_at - df.issue_time)[late].max()
        msgs.append(f"{int(late.sum())} rows use inputs available after issue time (worst by {worst})")
    return msgs


def no_stitched_weather(weather_sources: Iterable[str], rain_products: Iterable[str] = ()) -> List[str]:
    """2. No stitched/reanalysis weather and no revised (Final) rainfall in features."""
    msgs = []
    bad = set(weather_sources) & FORBIDDEN_WEATHER_SOURCES
    if bad:
        msgs.append(f"forbidden weather sources in a primary run: {sorted(bad)}")
    bad_rain = set(rain_products) & FORBIDDEN_FEATURE_RAIN_PRODUCTS
    if bad_rain:
        msgs.append(f"revised rainfall products used as features: {sorted(bad_rain)}")
    return msgs


def fit_cutoff(fit_windows: pd.DataFrame, cfg: SplitConfig, what: str) -> List[str]:
    """3. A model or the label model was fitted only on windows ending by the training cutoff."""
    if fit_windows.empty:
        return [f"{what}: no fitting windows recorded"]
    latest = fit_windows.window_end.max()
    cutoff = splits.train_cutoff(cfg)
    return [f"{what} was fitted on data up to {latest}, after the training cutoff {cutoff}"] if latest > cutoff else []


def split_separation(df: pd.DataFrame, cfg: SplitConfig) -> List[str]:
    """4. Each evaluated window lies entirely inside the split it is labelled with (so gaps hold)."""
    actual = splits.assign(df, cfg)
    wrong = actual.ne(df["split"]) | actual.isna()
    return [f"{int(wrong.sum())} rows are outside their stated split or in a gap"] if wrong.any() else []


def label_evidence_not_features(feature_record_ids: Iterable[int], evidence_record_ids: Iterable[int]) -> List[str]:
    """5. No source record used as label evidence is also a feature input."""
    both: Set[int] = set(feature_record_ids) & set(evidence_record_ids)
    return [f"{len(both)} label-evidence records are also feature inputs, e.g. {sorted(both)[:5]}"] if both else []


def yearly_lag(df: pd.DataFrame, lag_years: int = 1) -> List[str]:
    """6. Yearly imagery layers come from at least lag_years before the issue year (Phase 2)."""
    msgs = []
    issue_year = df.issue_time.dt.year
    for col in ("emb_year", "lst_year"):
        if col in df:
            bad = df[col].notna() & (df[col] > issue_year - lag_years)
            if bad.any():
                msgs.append(f"{int(bad.sum())} rows use a {col} layer newer than issue year - {lag_years}")
    return msgs


def provenance(df: pd.DataFrame) -> List[str]:
    """7. The model version, feature version and split are saved with every prediction."""
    msgs = []
    for col in PROVENANCE_COLUMNS:
        if col not in df:
            msgs.append(f"missing column {col}")
        elif df[col].isna().any():
            msgs.append(f"{int(df[col].isna().sum())} rows have no {col}")
    return msgs


@dataclass
class RunInputs:
    predictions: pd.DataFrame            # issue_time, window_start, window_end, max_available_at, split, ...
    model_fit_windows: pd.DataFrame      # window_start, window_end of every row used to fit the model
    label_model_fit_windows: pd.DataFrame
    weather_sources: Set[str]
    rain_products: Set[str] = field(default_factory=set)
    feature_record_ids: Set[int] = field(default_factory=set)
    evidence_record_ids: Set[int] = field(default_factory=set)
    yearly_lag_years: Optional[int] = 1


def run_all(inputs: RunInputs, cfg: SplitConfig) -> None:
    p = inputs.predictions
    failures = (
        available_at(p)
        + no_stitched_weather(inputs.weather_sources, inputs.rain_products)
        + fit_cutoff(inputs.model_fit_windows, cfg, "model")
        + fit_cutoff(inputs.label_model_fit_windows, cfg, "label model")
        + split_separation(p, cfg)
        + label_evidence_not_features(inputs.feature_record_ids, inputs.evidence_record_ids)
        + (yearly_lag(p, inputs.yearly_lag_years) if inputs.yearly_lag_years is not None else [])
        + provenance(p)
    )
    if failures:
        raise LeakageError("no-hindsight checks failed:\n- " + "\n- ".join(failures))
