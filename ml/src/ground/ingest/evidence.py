"""Load and check hand-collected flood evidence sheets (docs/evidence_collection.md).

  python -m ground.ingest.evidence data/raw/evidence/*.csv

Prints every problem with its file and row, then writes the valid rows to
data/interim/evidence.parquet with cell assignment. Rows with district-level location are kept
but get no cell: they are too coarse for a single cell.
"""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import h3
import pandas as pd

from ground.labels.protocol import QUALITIES

COLUMNS = ["source_type", "source_name", "source_group", "url", "published_at", "event_start", "event_end",
           "time_precision", "place_text", "lat", "lon", "location_precision", "severity", "quality", "notes"]
SOURCE_TYPES = {"agency", "news", "post", "other"}
PRECISIONS = {"exact", "street", "neighbourhood", "district"}
CELL_PRECISIONS = {"exact", "street", "neighbourhood"}
TIME_PRECISIONS = {"hour", "day"}


def _ts(v) -> Optional[pd.Timestamp]:
    if pd.isna(v) or str(v).strip() == "":
        return None
    t = pd.Timestamp(str(v))
    if t.tzinfo is None:
        raise ValueError(f"{v!r} has no timezone; add +01:00 for Lagos time")
    return t.tz_convert("UTC")


def check(df: pd.DataFrame, cells: Sequence[str], resolution: int, period: Tuple[pd.Timestamp, pd.Timestamp],
          source: str = "") -> Tuple[pd.DataFrame, List[str]]:
    """Return (valid rows with cell_id, problems). Row numbers match the spreadsheet (header = row 1)."""
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        return df.iloc[0:0], [f"{source}: missing columns {missing}"]
    cellset = set(cells)
    out, problems = [], []
    for i, r in df.iterrows():
        where = f"{source} row {i + 2}"
        errs = []
        try:
            start, end, pub = _ts(r.event_start), _ts(r.event_end), _ts(r.published_at)
        except ValueError as e:
            problems.append(f"{where}: {e}")
            continue
        if start is None:
            errs.append("event_start is required")
        elif end is not None and end < start:
            errs.append("event_end is before event_start")
        elif not period[0] <= start < period[1]:
            errs.append(f"event_start {start:%Y-%m-%d} is outside the collection period")
        if pub is not None and start is not None and pub < start - pd.Timedelta(days=1):
            errs.append("published more than a day before the event started; check the dates")
        if r.source_type not in SOURCE_TYPES:
            errs.append(f"source_type must be one of {sorted(SOURCE_TYPES)}")
        if r.location_precision not in PRECISIONS:
            errs.append(f"location_precision must be one of {sorted(PRECISIONS)}")
        if r.time_precision not in TIME_PRECISIONS:
            errs.append(f"time_precision must be one of {sorted(TIME_PRECISIONS)}")
        if r.quality not in QUALITIES:
            errs.append(f"quality must be one of {list(QUALITIES)}")
        if pd.isna(r.source_group) or str(r.source_group).strip() == "":
            errs.append("source_group is required")
        try:
            sev = int(r.severity)
            if not 0 <= sev <= 3:
                raise ValueError
        except (TypeError, ValueError):
            errs.append("severity must be 0, 1, 2 or 3")
            sev = None
        try:
            lat, lon = float(r.lat), float(r.lon)
        except (TypeError, ValueError):
            errs.append("lat and lon must be numbers")
            lat = lon = None
        cell = None
        if lat is not None and lon is not None:
            c = h3.latlng_to_cell(lat, lon, resolution)
            if c not in cellset:
                errs.append(f"({lat}, {lon}) is outside the pilot grid; check lat/lon order")
            elif r.location_precision in CELL_PRECISIONS:
                cell = c
        if errs:
            problems.extend(f"{where}: {e}" for e in errs)
            continue
        rec = r.to_dict()
        rec.update(event_start=start, event_end=end, published_at=pub, severity=sev, cell_id=cell,
                   source_file=source, source_row=i + 2)
        out.append(rec)
    return pd.DataFrame(out), problems


def leads(labels: pd.DataFrame, n: int = 30, min_mm: float = 20.0) -> pd.DataFrame:
    """The rainiest windows (pilot mean of observed IMERG Final rain), as a checklist of dates to
    search for flood reports. A window starting at 13:00 on day D mostly covers the night and
    morning of D+1, which is when reports appear, so both dates are given.

    This only says where to look. Rain is never evidence of flooding (§6.2)."""
    w = (labels.groupby("window_start").observed_rain_mm.agg(pilot_mean_mm="mean", wettest_cell_mm="max",
                                                             cells_observed="count")
         .dropna().query("pilot_mean_mm >= @min_mm").sort_values("pilot_mean_mm", ascending=False).head(n))
    out = w.reset_index()
    local = pd.to_datetime(out.window_start).dt.tz_convert("Africa/Lagos")
    out["window_lagos"] = local.dt.strftime("%a %d %b %Y 13:00") + " to " + (local + pd.Timedelta(days=1)).dt.strftime("%a %d %b 13:00")
    out["search_dates"] = local.dt.strftime("%d %b %Y") + ", " + (local + pd.Timedelta(days=1)).dt.strftime("%d %b %Y")
    d0, d1 = local.dt.strftime("%m/%d/%Y"), (local + pd.Timedelta(days=2)).dt.strftime("%m/%d/%Y")
    out["news_search"] = ("https://www.google.com/search?tbm=nws&q=Lagos+flood+Yaba+OR+Bariga+OR+Akoka+OR+%22Ebute+Metta%22"
                          "+OR+Shomolu&tbs=cdr:1,cd_min:" + d0 + ",cd_max:" + d1)
    out["checked_by"], out["reports_found"], out["notes"] = "", "", ""
    for c in ("pilot_mean_mm", "wettest_cell_mm"):
        out[c] = out[c].round(1)
    return out[["window_lagos", "search_dates", "pilot_mean_mm", "wettest_cell_mm", "cells_observed",
                "news_search", "checked_by", "reports_found", "notes"]]


def main(argv: "List[str] | None" = None) -> None:
    from ground.config import load_experiment
    from ground.evaluation.splits import bounds
    from ground.pipeline import CELLS, CONFIGS, DATA

    ap = argparse.ArgumentParser(description="Check evidence sheets and assign cells.")
    ap.add_argument("files", nargs="+", type=Path)
    args = ap.parse_args(argv)
    exp = load_experiment(CONFIGS / "experiment.yaml")
    cells = pd.read_parquet(CELLS).cell_id
    # Collection is limited to the training period until the protocol is frozen.
    period = bounds(exp.splits.train)

    frames, problems = [], []
    for f in args.files:
        ok, errs = check(pd.read_csv(f, dtype=str), cells, exp.h3_resolution, period, f.name)
        frames.append(ok)
        problems += errs
    valid = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    for p in problems:
        print("FIX:", p)
    if len(valid):
        out = DATA / "interim" / "evidence.parquet"
        out.parent.mkdir(parents=True, exist_ok=True)
        valid.to_parquet(out, index=False)
        print(f"{len(valid)} valid rows ({valid.cell_id.notna().sum()} assigned to a cell) -> {out}")
    print(f"{len(problems)} problems")


if __name__ == "__main__":
    main()
