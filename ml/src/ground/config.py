"""Load and validate configs/experiment.yaml and configs/study_area.yaml."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class SplitConfig:
    train: Tuple[date, date]
    development: Tuple[date, date]
    holdout: Tuple[date, date]
    gap_days: int
    frozen: bool


@dataclass(frozen=True)
class ExperimentConfig:
    raw: Dict[str, Any]
    h3_resolution: int
    cv_block_resolution: int
    grid_version: str
    window_hours: int
    issue_hour_utc: int
    forecast_variables: List[str]
    forecast_models: List[str]
    max_lead_offset_days: int
    publication_delay_hours: float
    feature_rain_product: str
    antecedent_hours: List[int]
    dry_window_mm: float
    qualifying_severity: int
    sar_could_flood_mm: Optional[float]
    protocol_version: str
    yearly_imagery_lag_years: int
    splits: SplitConfig
    heat_splits: Optional[SplitConfig] = None   # D-028: heat's own train/development; same hold-out and lock


@dataclass(frozen=True)
class StudyArea:
    name: Optional[str]
    bbox: Optional[Tuple[float, float, float, float]]
    boundary_geojson: Optional[Path]


def _date(v: Any, field: str) -> date:
    try:
        return v if isinstance(v, date) else date.fromisoformat(str(v))
    except ValueError as e:
        raise ConfigError(f"{field}: not an ISO date: {v!r}") from e


def _range(v: Any, field: str) -> Tuple[date, date]:
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise ConfigError(f"{field}: expected [start, end]")
    start, end = _date(v[0], field), _date(v[1], field)
    if end < start:
        raise ConfigError(f"{field}: end before start")
    return start, end


def parse_experiment(raw: Dict[str, Any]) -> ExperimentConfig:
    t, f, s = raw["target"], raw["forecast"], raw["splits"]

    # These are frozen contract values (§2); changing them is a new study, not a tweak.
    if t["window_hours"] != 24 or t["interval"] != "[start, end)":
        raise ConfigError("target must be a 24-hour [start, end) window (§2)")
    if f.get("allow_stitched_in_primary", False):
        raise ConfigError("stitched Historical Forecast data is never allowed in primary runs (§2.1)")
    if not f.get("live_uses_training_rule", True):
        raise ConfigError("live inference must use the training forecast-selection rule (§2.1 rule 4)")
    if raw["rainfall_obs"]["feature_product"] == "imerg-final":
        raise ConfigError("IMERG Final is published months late and can't be a feature (§5.2)")
    if raw["rainfall_obs"].get("label_fallback_product") not in (None, "imerg-late"):
        raise ConfigError("the label rain fallback may only be IMERG Late (D-025)")
    emb = raw.get("embeddings")
    if emb is not None and int(emb.get("lag_years", 1)) < 1:
        raise ConfigError("yearly embeddings need lag_years >= 1: a same-year layer can contain that year's floods (C4)")
    if raw["evaluation"].get("random_row_split_allowed", False):
        raise ConfigError("random row splits are not allowed (§9.1)")

    splits = SplitConfig(
        train=_range(s["train"], "splits.train"),
        development=_range(s["development"], "splits.development"),
        holdout=_range(s["holdout"], "splits.holdout"),
        gap_days=int(s["gap_days"]),
        frozen=bool(s.get("frozen", False)),
    )
    _check_split_gaps(splits)

    lab = raw["labels"]
    grid = raw["study"]["grid"]
    res = int(grid["resolution"])
    block_res = int(grid.get("cv_block_resolution", res - 2))
    if not 0 <= block_res < res:
        raise ConfigError("cv_block_resolution must be coarser (smaller) than the grid resolution")
    if any(str(m).startswith("era5") for m in f["models"]):
        raise ConfigError("reanalysis (ERA5) is revised data and can't be a forecast input (§2.1)")
    heat = raw.get("heat")
    if heat is not None:
        if not str(heat.get("label_source", "")).startswith("era5"):
            raise ConfigError("heat.label_source must be an ERA5 reanalysis product (labels only)")
        missing = {"temperature_2m", "relative_humidity_2m"} - set(f["variables"])
        if missing:
            raise ConfigError(f"heat needs forecast variables {sorted(missing)}")
    heat_splits = None
    if heat is not None and heat.get("splits"):
        hs = heat["splits"]
        heat_splits = SplitConfig(
            train=_range(hs["train"], "heat.splits.train"),
            development=_range(hs["development"], "heat.splits.development"),
            holdout=splits.holdout, gap_days=splits.gap_days, frozen=splits.frozen)
        _check_split_gaps(heat_splits)
    if "best_match" in f["models"]:
        raise ConfigError("use named forecast models; best_match changes its underlying model over time")
    return ExperimentConfig(
        raw=raw,
        h3_resolution=res,
        cv_block_resolution=block_res,
        grid_version=str(grid["version"]),
        window_hours=int(t["window_hours"]),
        issue_hour_utc=int(t["issue_hour_utc"]),
        forecast_variables=list(f["variables"]),
        forecast_models=list(f["models"]),
        max_lead_offset_days=int(f["max_lead_offset_days"]),
        publication_delay_hours=float(f["publication_delay_hours"]),
        feature_rain_product=str(raw["rainfall_obs"]["feature_product"]),
        antecedent_hours=[int(h) for h in raw["rainfall_obs"]["antecedent_hours"]],
        dry_window_mm=float(lab["dry_window_mm"]),
        qualifying_severity=int(lab["qualifying_severity"]),
        sar_could_flood_mm=None if lab.get("sar_could_flood_mm") is None else float(lab["sar_could_flood_mm"]),
        protocol_version=str(lab["protocol_version"]),
        yearly_imagery_lag_years=int(raw["features"]["yearly_imagery_lag_years"]),
        splits=splits,
        heat_splits=heat_splits,
    )


def _check_split_gaps(s: SplitConfig) -> None:
    order = [("train", s.train), ("development", s.development), ("holdout", s.holdout)]
    for (n1, r1), (n2, r2) in zip(order, order[1:]):
        # Ranges are inclusive dates, so the first day after r1 is r1[1] + 1.
        gap = (r2[0] - r1[1]).days - 1
        if gap < s.gap_days:
            raise ConfigError(f"gap between {n1} and {n2} is {gap} days; need at least {s.gap_days}")


def load_experiment(path: "str | Path") -> ExperimentConfig:
    with open(path, encoding="utf8") as fh:
        return parse_experiment(yaml.safe_load(fh))


def load_study_area(path: "str | Path") -> StudyArea:
    path = Path(path)
    with open(path, encoding="utf8") as fh:
        raw = yaml.safe_load(fh) or {}
    bbox = raw.get("bbox")
    if bbox is not None:
        if len(bbox) != 4:
            raise ConfigError("bbox must be [min_lon, min_lat, max_lon, max_lat]")
        min_lon, min_lat, max_lon, max_lat = map(float, bbox)
        if not (-180 <= min_lon < max_lon <= 180 and -90 <= min_lat < max_lat <= 90):
            raise ConfigError(f"bbox is not a valid WGS84 box: {bbox}")
        bbox = (min_lon, min_lat, max_lon, max_lat)
    boundary = raw.get("boundary_geojson")
    return StudyArea(
        name=raw.get("name"),
        bbox=bbox,
        boundary_geojson=(path.parent / boundary) if boundary else None,
    )
