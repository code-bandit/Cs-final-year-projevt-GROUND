"""Label protocol v1 draft (§6, D-003). Three states: 1, 0 or None (unknown).

Positive: qualifying impact (severity >= 2) in the cell during the window, supported by one
high-quality item, or by medium-quality items from two or more independent sources.

Negative: needs an observation basis (§6.2), checked in this order:
  reviewer_confirmed  a reviewer-confirmed source explicitly reports no flooding
  sar_no_new_water    a Sentinel-1 pass in or within 24 h after the window shows no new water,
                      and observed window rain was above the "could have flooded" level
  dry_window          observed window rain below dry_window_mm

Unknown: everything else. The absence of reports never makes a negative.

Conflicts (positive evidence and a negative basis) become unknown and go to the review queue
(D-012). Low-quality reports alongside a negative basis keep the negative but are flagged for review.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence

import pandas as pd

QUALITIES = ("high", "medium", "low")
SAR_LOOKAHEAD = pd.Timedelta(hours=24)


@dataclass(frozen=True)
class Evidence:
    evidence_id: int
    cell_id: str
    event_start: pd.Timestamp
    event_end: Optional[pd.Timestamp]   # None = a single moment
    quality: str
    severity: int
    source_group: str                   # items from the same outlet or reposts share a group

    def __post_init__(self) -> None:
        if self.quality not in QUALITIES:
            raise ValueError(f"evidence {self.evidence_id}: quality must be one of {QUALITIES}")
        if not 0 <= self.severity <= 3:
            raise ValueError(f"evidence {self.evidence_id}: severity must be 0..3")

    def overlaps(self, start: pd.Timestamp, end: pd.Timestamp) -> bool:
        e_end = self.event_end if self.event_end is not None else self.event_start
        return self.event_start < end and e_end >= start


@dataclass(frozen=True)
class SarPass:
    pass_time: pd.Timestamp
    new_water: bool


@dataclass(frozen=True)
class ProtocolConfig:
    version: str
    qualifying_severity: int = 2
    dry_window_mm: float = 5.0
    sar_could_flood_mm: Optional[float] = None   # SAR negatives disabled until set from training data


@dataclass
class LabelDecision:
    label: Optional[int]
    negative_basis: Optional[str] = None
    evidence_ids: List[int] = field(default_factory=list)
    needs_review: bool = False
    rationale: str = ""


def resolve(
    cell_id: str,
    window_start: pd.Timestamp,
    window_end: pd.Timestamp,
    evidence: Sequence[Evidence],
    cfg: ProtocolConfig,
    window_rain_mm: Optional[float] = None,
    sar_passes: Sequence[SarPass] = (),
    reviewer_confirmed_no_flood: bool = False,
) -> LabelDecision:
    items = [e for e in evidence if e.cell_id == cell_id and e.overlaps(window_start, window_end)]
    qualifying = [e for e in items if e.severity >= cfg.qualifying_severity]
    high = [e for e in qualifying if e.quality == "high"]
    medium_groups = {e.source_group for e in qualifying if e.quality == "medium"}
    low = [e for e in qualifying if e.quality == "low"]

    positive = bool(high) or len(medium_groups) >= 2
    basis = _negative_basis(window_start, window_end, cfg, window_rain_mm, sar_passes, reviewer_confirmed_no_flood)
    ids = sorted(e.evidence_id for e in qualifying)

    if positive and basis:
        return LabelDecision(None, None, ids, True, f"conflict: positive evidence and negative basis {basis}")
    if positive:
        why = "high-quality report" if high else f"{len(medium_groups)} independent medium-quality sources"
        return LabelDecision(1, None, ids, False, why)
    if basis:
        return LabelDecision(0, basis, ids, bool(low or medium_groups),
                             basis + ("; weaker reports present, check" if (low or medium_groups) else ""))
    if qualifying:
        return LabelDecision(None, None, ids, True, "reports too weak for a positive and no negative basis")
    return LabelDecision(None, None, [], False, "no evidence either way")


def _negative_basis(
    start: pd.Timestamp,
    end: pd.Timestamp,
    cfg: ProtocolConfig,
    rain: Optional[float],
    sar_passes: Sequence[SarPass],
    reviewer_confirmed: bool,
) -> Optional[str]:
    if reviewer_confirmed:
        return "reviewer_confirmed"
    rain_known = rain is not None and not pd.isna(rain)
    if cfg.sar_could_flood_mm is not None and rain_known and rain >= cfg.sar_could_flood_mm:
        passes = [p for p in sar_passes if start <= p.pass_time < end + SAR_LOOKAHEAD]
        if passes and not any(p.new_water for p in passes):
            return "sar_no_new_water"
    if rain_known and rain < cfg.dry_window_mm:
        return "dry_window"
    return None
