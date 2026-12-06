"""Data audit (Milestone 1): rows, missingness, duplicates and time ranges for every stored input.

  python -m ground.pipeline audit        -> reports/data_audit.md

Read-only: it never downloads or changes data. Each section is a plain function on frames so it
can be tested on toy data; build() loads what exists on disk and render() writes the report.
A missing input is reported as missing, not skipped silently.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from ground.config import ExperimentConfig
from ground.evaluation import splits as splits_mod
from ground.ingest import manifest

FC_KEY = ["cell_id", "model", "variable", "valid_time", "lead_offset_days"]


@dataclass
class Audit:
    generated_at: str
    sections: Dict[str, object] = field(default_factory=dict)
    flags: List[str] = field(default_factory=list)


# ---------------------------------------------------------------- sources


def manifest_audit(records: pd.DataFrame, verify_checksums: bool = True) -> pd.DataFrame:
    """Per provider: records, files, repeated records, missing files, checksum mismatches, retrieval range."""
    if records.empty:
        return pd.DataFrame()
    r = records.copy()
    r["exists"] = [Path(p).exists() for p in r.path]
    if verify_checksums:
        r["checksum_ok"] = [
            (manifest.sha256_file(p) == c) if e else np.nan for p, c, e in zip(r.path, r.checksum_sha256, r.exists)
        ]
    else:
        r["checksum_ok"] = np.nan
    g = r.groupby("provider")
    out = pd.DataFrame({
        "records": g.size(),
        "files": g.path.nunique(),
        "missing_files": g.exists.apply(lambda s: int((~s).sum())),
        "checksum_mismatch": g.checksum_ok.apply(lambda s: int((s == False).sum())),  # noqa: E712
        "first_retrieved": g.retrieved_at.min().str[:10],
        "last_retrieved": g.retrieved_at.max().str[:10],
        "licence": g.licence.first(),
    })
    out["repeated_records"] = out.records - out.files
    return out.reset_index()


def unrecorded_files(raw_dir: Path, records: pd.DataFrame) -> List[str]:
    """Downloaded files with no manifest record (§5.3: every download is recorded)."""
    known = {str(Path(p).resolve()) for p in records.get("path", [])}
    skip = {"manifest.jsonl"}
    out = []
    for p in sorted(Path(raw_dir).rglob("*")):
        if p.is_file() and p.name not in skip and "evidence" not in p.parts and str(p.resolve()) not in known:
            out.append(str(p.relative_to(raw_dir)))
    return out


# ---------------------------------------------------------------- grid and forecasts


def grid_audit(cells: pd.DataFrame) -> Dict[str, object]:
    return {
        "cells": len(cells),
        "duplicate_cell_ids": int(cells.cell_id.duplicated().sum()),
        "cv_blocks": int(cells.cv_block.nunique()),
        "cells_per_block": f"{cells.groupby('cv_block').size().min()}–{cells.groupby('cv_block').size().max()}",
        "area_km2": round(float(cells.area_km2.sum()), 1),
        "grid_version": cells.grid_version.iloc[0] if len(cells) else None,
    }


def forecast_audit(rows: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    """Per model and lead: rows, null share, valid-time range, first non-null hour. Duplicated keys
    from overlapping downloads are counted, and any key whose copies disagree is a conflict."""
    dup = rows.duplicated(FC_KEY, keep=False)
    conflicts = 0
    if dup.any():
        conflicts = int((rows[dup].groupby(FC_KEY, observed=True).value.nunique(dropna=False) > 1).sum())
    u = rows.drop_duplicates(FC_KEY)
    keys = ["variable", "model", "lead_offset_days"]
    g = u.groupby(keys, observed=True)
    per_model = pd.DataFrame({
        "rows": g.size(),
        "null_share": g.value.apply(lambda s: s.isna().mean()),
        "valid_from": g.valid_time.min(),
        "valid_to": g.valid_time.max(),
        "first_non_null": u[u.value.notna()].groupby(keys, observed=True).valid_time.min(),
    }).reset_index()
    # Monthly null share for day-1 values (the lead most windows use), one column per variable and model.
    d1 = u[u.lead_offset_days == 1]
    short = {"precipitation": "rain", "temperature_2m": "temp", "relative_humidity_2m": "rh"}
    monthly = (d1.assign(month=d1.valid_time.dt.strftime("%Y-%m"),
                         col=d1.variable.astype(str).map(lambda v: short.get(v, v)) + " "
                         + d1.model.astype(str).str.split("_").str[0])
                 .groupby(["month", "col"], observed=True).value.apply(lambda s: s.isna().mean())
                 .unstack("col"))
    summary = pd.DataFrame([{
        "rows_stored": len(rows), "duplicate_rows": int(rows.duplicated(FC_KEY).sum()),
        "conflicting_keys": conflicts, "unique_rows": len(u),
    }])
    return {"summary": summary, "per_model": per_model, "monthly_null_day1": monthly}


# ---------------------------------------------------------------- features


def features_audit(df: pd.DataFrame, exp: ExperimentConfig) -> Dict[str, object]:
    df = df.copy()
    df["split"] = df.split.fillna("none (gap or boundary)")
    complete = df.miss_fc_hours == 0
    late = (df.max_available_at > df.issue_time) & df.max_available_at.notna()
    by_split = df.assign(complete=complete).groupby("split").agg(
        issue_days=("issue_time", "nunique"), rows=("cell_id", "size"),
        complete_share=("complete", "mean"), mean_missing_hours=("miss_fc_hours", "mean"),
        first_issue=("issue_time", "min"), last_issue=("issue_time", "max"),
    )
    month = df.issue_time.dt.strftime("%Y-%m")
    aggs = dict(
        issue_days=("issue_time", "nunique"), complete_share=("complete", "mean"),
        rain_median=("wx_fc_rain_window_sum", "median"),
        rain_p90=("wx_fc_rain_window_sum", lambda s: s.quantile(0.9)),
        rain_max=("wx_fc_rain_window_sum", "max"),
        wet_windows=("wx_fc_rain_window_sum", lambda s: (s >= exp.dry_window_mm).mean()),
    )
    if "wx_fc_twb_max_window" in df:
        aggs.update(tmax_median=("wx_fc_tmax_window", "median"),
                    twb_max_median=("wx_fc_twb_max_window", "median"),
                    twb_max_max=("wx_fc_twb_max_window", "max"))
    by_month = df.assign(month=month, complete=complete).groupby("month").agg(**aggs)
    incomplete_days = df[~complete].issue_time.dt.strftime("%Y-%m-%d").unique().tolist()
    per_day = df.groupby("issue_time").wx_fc_rain_window_sum.agg(["min", "max"])
    return {
        "summary": pd.DataFrame([{
            "rows": len(df), "cells": df.cell_id.nunique(), "issue_days": df.issue_time.nunique(),
            "first_issue": df.issue_time.min(), "last_issue": df.issue_time.max(),
            "duplicate_cell_issue": int(df.duplicated(["cell_id", "issue_time"]).sum()),
            "rows_without_available_at": int(df.max_available_at.isna().sum()),
            "rows_available_after_issue": int(late.sum()),
            "complete_share": complete.mean(),
            "complete_heat_share": (df.miss_heat_hours == 0).mean() if "miss_heat_hours" in df else np.nan,
            "windows_missing_a_model": int((df.get("n_fc_models", pd.Series(dtype=int))
                                            .between(1, len(exp.forecast_models) - 1)).sum()),
            "median_spread_across_cells_mm": (per_day["max"] - per_day["min"]).median(),
        }]),
        "by_split": by_split.reset_index(),
        "by_month": by_month.reset_index(),
        "lead_offsets": df.fc_max_lead_offset_days.value_counts(dropna=False).sort_index(),
        "null_share": df.isna().mean()[lambda s: s > 0].sort_values(ascending=False),
        "incomplete_days": incomplete_days,
    }


# ---------------------------------------------------------------- terrain, rainfall, evidence


def terrain_audit(frames: Dict[str, pd.DataFrame], cell_ids: Sequence[str]) -> pd.DataFrame:
    out = []
    for product, t in frames.items():
        num = t.select_dtypes("number").drop(columns=["n_pixels", "n_buildings"], errors="ignore")
        for c in num:
            out.append({"product": product, "feature": c, "cells": int(t[c].notna().sum()),
                        "missing": int(t[c].isna().sum()), "min": t[c].min(), "median": t[c].median(),
                        "max": t[c].max()})
        missing_cells = len(set(cell_ids) - set(t.cell_id))
        out.append({"product": product, "feature": "(cells absent from file)", "cells": len(t),
                    "missing": missing_cells, "min": np.nan, "median": np.nan, "max": np.nan})
    return pd.DataFrame(out)


def rainfall_audit(frames: Dict[str, Optional[pd.DataFrame]]) -> pd.DataFrame:
    out = []
    for product, r in frames.items():
        if r is None or r.empty:
            out.append({"product": product, "status": "not downloaded"})
            continue
        px = r.drop_duplicates(["imerg_pixel", "obs_start"])
        span = (px.obs_start.max() - px.obs_start.min()) + pd.Timedelta(minutes=30)
        expected = span / pd.Timedelta(minutes=30) * px.imerg_pixel.nunique()
        out.append({"product": product, "status": "present", "from": px.obs_start.min(),
                    "to": px.obs_end.max(), "pixels": px.imerg_pixel.nunique(),
                    "half_hours_observed_share": len(px) / expected if expected else np.nan,
                    "duplicate_rows": int(r.duplicated(["cell_id", "obs_start"]).sum())})
    return pd.DataFrame(out)


def heatobs_audit(obs: Optional[pd.DataFrame]) -> pd.DataFrame:
    """Observed heat (ERA5-Land) used only for heat labels."""
    if obs is None or obs.empty:
        return pd.DataFrame([{"source": "era5 (labels only)", "status": "not downloaded"}])
    o = obs.drop_duplicates(["cell_id", "valid_time"])
    span_h = (o.valid_time.max() - o.valid_time.min()) / pd.Timedelta(hours=1) + 1
    tw = o.wetbulb
    return pd.DataFrame([{
        "source": f"{o['product'].iloc[0]} (labels only)", "status": "present",
        "from": o.valid_time.min(), "to": o.valid_time.max(), "cells": o.cell_id.nunique(),
        "distinct_series": o.groupby("cell_id").temperature_2m.apply(tuple).nunique(),
        "hours_observed_share": tw.notna().sum() / (span_h * o.cell_id.nunique()),
        "wetbulb_median": tw.median(), "wetbulb_p99": tw.quantile(0.99), "wetbulb_max": tw.max(),
        "duplicate_rows": int(obs.duplicated(["cell_id", "valid_time"]).sum()),
    }])


def evidence_audit(ev: Optional[pd.DataFrame], exp: ExperimentConfig) -> pd.DataFrame:
    """Evidence items per split period. Counts only, never label decisions."""
    rows = []
    for name in splits_mod.NAMES:
        s, e = splits_mod.bounds(getattr(exp.splits, name))
        if ev is None or ev.empty:
            rows.append({"split": name, "items": 0, "assigned_to_cell": 0, "qualifying_severity": 0,
                         "distinct_cell_days": 0, "source_groups": 0})
            continue
        t = pd.to_datetime(ev.event_start, utc=True)
        sel = ev[(t >= s) & (t < e)]
        cellsel = sel[sel.cell_id.notna()]
        rows.append({
            "split": name, "items": len(sel), "assigned_to_cell": len(cellsel),
            "qualifying_severity": int((cellsel.severity >= exp.qualifying_severity).sum()),
            "distinct_cell_days": cellsel.assign(d=pd.to_datetime(cellsel.event_start, utc=True).dt.date)
                                         .drop_duplicates(["cell_id", "d"]).shape[0],
            "source_groups": sel.source_group.nunique(),
        })
    return pd.DataFrame(rows)


def label_readiness(features: pd.DataFrame, evidence: pd.DataFrame, final_rain_present: bool) -> pd.DataFrame:
    """What labels are even possible per split right now. Positives need evidence; negatives need a
    basis (dry-window Final rain, or SAR once set). Until then every cell-window stays unknown."""
    f = features[features.split.notna()]
    out = f.groupby("split").size().rename("cell_windows").to_frame()
    ev = evidence.set_index("split")
    out["evidence_cell_days"] = ev.distinct_cell_days.reindex(out.index).fillna(0).astype(int)
    out["negative_basis_available"] = "yes (Final rain)" if final_rain_present else "no (no Final rain yet)"
    out["max_known_share"] = (out.evidence_cell_days / out.cell_windows) if not final_rain_present else np.nan
    return out.reset_index()


# ---------------------------------------------------------------- flags


def flags_for(a: Audit) -> List[str]:
    f: List[str] = []
    s = a.sections
    m = s.get("manifest")
    if isinstance(m, pd.DataFrame) and not m.empty:
        if m.missing_files.sum():
            f.append(f"{int(m.missing_files.sum())} manifest records point to files that no longer exist")
        if m.checksum_mismatch.sum():
            f.append(f"{int(m.checksum_mismatch.sum())} files don't match their manifest checksum")
    if s.get("unrecorded"):
        f.append(f"{len(s['unrecorded'])} downloaded files have no manifest record")
    fc = s.get("forecast")
    if fc:
        sm = fc["summary"].iloc[0]
        if sm.conflicting_keys:
            f.append(f"{sm.conflicting_keys} forecast values were downloaded twice with different values")
    ft = s.get("features")
    if ft:
        sm = ft["summary"].iloc[0]
        if sm.rows_available_after_issue:
            f.append(f"LEAKAGE: {sm.rows_available_after_issue} feature rows use inputs available after issue time")
        if sm.duplicate_cell_issue:
            f.append(f"{sm.duplicate_cell_issue} duplicate (cell, issue time) feature rows")
        if ft["incomplete_days"]:
            f.append(f"{len(ft['incomplete_days'])} issue days have incomplete forecast windows")
    r = s.get("rainfall")
    if isinstance(r, pd.DataFrame):
        for _, row in r[r.status != "present"].iterrows():
            f.append(f"observed rainfall {row['product']} not downloaded (D-014)")
    h = s.get("heatobs")
    if isinstance(h, pd.DataFrame) and (h.status != "present").any():
        f.append("observed heat (ERA5-Land) for heat labels not downloaded (D-016)")
    ev = s.get("evidence")
    if isinstance(ev, pd.DataFrame) and ev["items"].sum() == 0:
        f.append("no flood evidence collected: Milestone 0 needs at least one usable source (stop rule, §16)")
    return f


# ---------------------------------------------------------------- render


def _fmt(v) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "–"
    if isinstance(v, pd.Timestamp):
        return v.strftime("%Y-%m-%d %H:%M") if (v.hour or v.minute) else v.strftime("%Y-%m-%d")
    if isinstance(v, (float, np.floating)):
        return f"{v:.3f}" if abs(v) < 1 else f"{v:,.1f}"
    if isinstance(v, (int, np.integer)):
        return f"{v:,}"
    return str(v)


def md_table(df: pd.DataFrame, share_cols: Sequence[str] = ()) -> str:
    if df is None or len(df) == 0:
        return "_none_\n"
    cols = list(df.columns)
    lines = ["| " + " | ".join(str(c) for c in cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        cells = []
        for c in cols:
            v = r[c]
            cells.append(f"{v:.1%}" if c in share_cols and isinstance(v, (float, np.floating)) and not np.isnan(v)
                         else _fmt(v))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def render(a: Audit, exp: ExperimentConfig) -> str:
    s = a.sections
    out = [
        "# Data audit (Milestone 1)",
        "",
        f"Generated {a.generated_at} by `python -m ground.pipeline audit`. Do not edit by hand; rerun instead.",
        f"Grid `{exp.grid_version}`, issue hour {exp.issue_hour_utc:02d}:00 UTC, 24 h windows. "
        "All times UTC. Read-only: the hold-out is not touched.",
        "",
        "## Flags",
        "",
        *([f"- {x}" for x in a.flags] or ["- none"]),
        "",
        "## 1. Sources (manifest)",
        "",
        md_table(s.get("manifest")),
    ]
    if s.get("unrecorded"):
        out += ["Files without a manifest record:", "", *[f"- `{p}`" for p in s["unrecorded"][:20]], ""]
    g = s.get("grid")
    out += ["## 2. Grid", "", md_table(pd.DataFrame([g])) if g else "_cells.parquet missing_\n"]

    fc = s.get("forecast")
    out += ["## 3. Forecast rows (Open-Meteo Previous Runs)", ""]
    if fc:
        out += [md_table(fc["summary"]), "Per model and lead (`lead_offset_days`), after removing duplicates:", "",
                md_table(fc["per_model"], ["null_share"]),
                "Share of missing day-1 values per month:", "",
                md_table(fc["monthly_null_day1"].reset_index(), list(fc["monthly_null_day1"].columns))]
    else:
        out += ["_no forecast rows_", ""]

    ft = s.get("features")
    out += ["## 4. Window features", ""]
    if ft:
        out += [md_table(ft["summary"], ["complete_share"]),
                "By split (a window counts only if it lies entirely inside a split):", "",
                md_table(ft["by_split"], ["complete_share"]),
                f"By month (`wet_windows` = share of cell-windows with forecast rain ≥ {exp.dry_window_mm:g} mm):", "",
                md_table(ft["by_month"], ["complete_share", "wet_windows"]),
                "Largest lead offset used per window: "
                + ", ".join(f"N={'none' if pd.isna(k) else int(k)}: {v:,}" for k, v in ft["lead_offsets"].items()), "",
                "Columns with missing values: "
                + (", ".join(f"`{k}` {v:.1%}" for k, v in ft["null_share"].items()) or "none"), ""]
        days = ft["incomplete_days"]
        if days:
            shown = ", ".join(days[:15]) + (f" … and {len(days) - 15} more" if len(days) > 15 else "")
            out += [f"Issue days with incomplete windows ({len(days)}): {shown}", ""]
    else:
        out += ["_no feature file_", ""]

    out += ["## 5. Static features (terrain, built environment)", "", md_table(s.get("terrain")),
            "## 6. Observed rainfall (IMERG)", "", md_table(s.get("rainfall"), ["half_hours_observed_share"]),
            "## 7. Observed heat (ERA5-Land, labels only)", "", md_table(s.get("heatobs"), ["hours_observed_share"]),
            "## 8. Flood evidence and label readiness", "",
            "Evidence items by the period their event started in (counts only; labels come from the protocol):", "",
            md_table(s.get("evidence")),
            "Labels possible today (every other cell-window is **unknown**, never negative):", "",
            md_table(s.get("labels"), ["max_known_share"])]
    return "\n".join(out).rstrip() + "\n"


# ---------------------------------------------------------------- build from disk


def build(data: Path, exp: ExperimentConfig, feature_file: Optional[Path] = None,
          verify_checksums: bool = True) -> Audit:
    a = Audit(generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    man = data / "raw" / "manifest.jsonl"
    records = pd.DataFrame([json.loads(x) for x in man.read_text(encoding="utf8").splitlines() if x.strip()]) \
        if man.exists() else pd.DataFrame()
    a.sections["manifest"] = manifest_audit(records, verify_checksums)
    a.sections["unrecorded"] = unrecorded_files(data / "raw", records) if (data / "raw").exists() else []

    cells_path = data / "processed" / "cells.parquet"
    cells = pd.read_parquet(cells_path) if cells_path.exists() else None
    if cells is not None:
        a.sections["grid"] = grid_audit(cells)

    fc_files = sorted((data / "interim" / "openmeteo" / exp.grid_version).glob("*.parquet"))
    if fc_files:
        import pyarrow.parquet as pq

        cols = ["cell_id", "model", "variable", "valid_time", "lead_offset_days", "value"]
        rows = pd.concat([pq.read_table(f, columns=cols, read_dictionary=["cell_id", "model", "variable"]).to_pandas()
                          for f in fc_files], ignore_index=True)
        for c in ("cell_id", "model", "variable"):
            rows[c] = rows[c].astype("category")
        a.sections["forecast"] = forecast_audit(rows)
        del rows

    if feature_file is None:
        # The newest feature version, and within it the widest date range (largest file).
        cands = sorted((data / "processed").glob("features_*.parquet"),
                       key=lambda p: (p.stem.split("_")[1], p.stat().st_size))
        feature_file = cands[-1] if cands else None
    feats = pd.read_parquet(feature_file) if feature_file else None
    if feats is not None:
        a.sections["features"] = features_audit(feats, exp)
        a.sections["feature_file"] = feature_file.name

    proc = data / "processed"
    tfiles = {f"terrain {p.stem.split('_')[1]}": pd.read_parquet(p) for p in sorted(proc.glob("terrain_*.parquet"))}
    tfiles.update({f"OSM {p.stem.split('_')[1]}": pd.read_parquet(p) for p in sorted(proc.glob("built_*.parquet"))})
    a.sections["terrain"] = terrain_audit(tfiles, cells.cell_id if cells is not None else [])

    rain = {}
    for product in ("imerg-early", "imerg-late", "imerg-final"):
        files = sorted((data / "interim" / "imerg" / exp.grid_version / product).glob("*.parquet"))
        rain[product] = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True) if files else None
    a.sections["rainfall"] = rainfall_audit(rain)

    hfiles = sorted((data / "interim" / "heatobs" / exp.grid_version).glob("*.parquet"))
    a.sections["heatobs"] = heatobs_audit(pd.concat([pd.read_parquet(f) for f in hfiles], ignore_index=True)
                                          if hfiles else None)

    ev_path = data / "interim" / "evidence.parquet"
    ev = pd.read_parquet(ev_path) if ev_path.exists() else None
    a.sections["evidence"] = evidence_audit(ev, exp)
    if feats is not None:
        a.sections["labels"] = label_readiness(feats, a.sections["evidence"], rain["imerg-final"] is not None)

    a.flags = flags_for(a)
    return a
