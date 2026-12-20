"""Label audit tools (Milestone 2, §6.5): protocol labels, review sampling, agreement, counts.

  protocol_labels()   the v1 protocol applied to every cell-window (flood)
  sample_for_review() a stratified, blind sample written as one sheet per reviewer
  read_reviews()      checks a returned sheet and says what to fix
  agreement()         Cohen's kappa between two reviewers, and the items they disagree on
  reviewed_set()      agreed items + the third reviewer's decisions -> the reviewed set
  label_counts()      positives, negatives by basis, unknowns and prevalence per period

The reviewed set only measures labels and models; it never trains a labelling function (§6.5).
Reviewers see the evidence and observed rain, never the protocol's label, so they judge independently.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from ground.labels.protocol import Evidence, ProtocolConfig, SarPass, resolve

LABELS = ("1", "0", "unknown")
BASES = ("dry_window", "sar_no_new_water", "reviewer_confirmed")
SHEET_COLUMNS = ["review_id", "hazard", "cell_id", "window_start_lagos", "window_end_lagos", "map_link",
                 "observed_rain_mm", "evidence", "label", "negative_basis", "rationale", "reviewer"]
FILL = ["label", "negative_basis", "rationale", "reviewer"]
LAGOS = "Africa/Lagos"


# ---------------------------------------------------------------- protocol labels


def evidence_objects(ev: pd.DataFrame) -> List[Evidence]:
    """Rows from the evidence loader that were assigned to a cell."""
    out = []
    for i, r in ev[ev.cell_id.notna()].reset_index(drop=True).iterrows():
        end = r.event_end if not pd.isna(r.event_end) else None
        out.append(Evidence(i, r.cell_id, pd.Timestamp(r.event_start).tz_convert("UTC"),
                            pd.Timestamp(end).tz_convert("UTC") if end is not None else None,
                            r.quality, int(r.severity), str(r.source_group)))
    return out


def protocol_labels(windows: pd.DataFrame, evidence: Sequence[Evidence], cfg: ProtocolConfig,
                    window_rain: Optional[pd.DataFrame] = None,
                    sar: Optional[Dict[str, List[SarPass]]] = None) -> pd.DataFrame:
    """windows: cell_id, window_start, window_end, split. window_rain (optional): cell_id,
    window_start, rain_mm (NaN unless the window was fully observed) and optionally rain_product.
    sar (optional): usable Sentinel-1 passes per cell (D-026)."""
    rain, product = {}, {}
    if window_rain is not None:
        rain = {(r.cell_id, r.window_start): r.rain_mm for r in window_rain.itertuples()}
        if "rain_product" in window_rain:
            product = {(r.cell_id, r.window_start): r.rain_product for r in window_rain.itertuples()}
    sar = sar or {}
    by_cell: Dict[str, List[Evidence]] = {}
    for e in evidence:
        by_cell.setdefault(e.cell_id, []).append(e)
    rows = []
    for w in windows.itertuples():
        mm = rain.get((w.cell_id, w.window_start))
        d = resolve(w.cell_id, w.window_start, w.window_end, by_cell.get(w.cell_id, []), cfg, window_rain_mm=mm,
                    sar_passes=sar.get(w.cell_id, ()))
        rows.append({"cell_id": w.cell_id, "window_start": w.window_start, "window_end": w.window_end,
                     "split": w.split, "hazard": "flood", "label": d.label, "negative_basis": d.negative_basis,
                     "evidence_ids": ",".join(map(str, d.evidence_ids)), "needs_review": d.needs_review,
                     "rationale": d.rationale, "observed_rain_mm": mm,
                     "rain_product": product.get((w.cell_id, w.window_start)), "protocol_version": cfg.version})
    out = pd.DataFrame(rows)
    out["label"] = out["label"].astype("Int64")            # nullable: unknown stays NA, never 0
    return out


def label_counts(labels: pd.DataFrame, by: str = "split", rainy_window_mm: Optional[float] = None) -> pd.DataFrame:
    """§9.4: counts with every report. Prevalence is among known labels only."""
    g = labels.groupby(by, dropna=False)
    out = pd.DataFrame({
        "cell_windows": g.size(),
        "positive": g.label.apply(lambda s: int((s == 1).sum())),
        "negative": g.label.apply(lambda s: int((s == 0).sum())),
        "unknown": g.label.apply(lambda s: int(s.isna().sum())),
        "needs_review": g.needs_review.sum().astype(int),
    })
    neg = (labels.label == 0).fillna(False)
    for b in BASES:
        out[f"neg_{b}"] = (neg & (labels.negative_basis == b)).groupby(labels[by], dropna=False).sum().astype(int)
    known = out.positive + out.negative
    out["prevalence"] = (out.positive / known).where(known > 0)
    if rainy_window_mm is not None:
        rainy = neg & (labels.observed_rain_mm >= rainy_window_mm)
        out["rainy_negatives"] = rainy.groupby(labels[by], dropna=False).sum().astype(int)
    return out.reset_index()


# ---------------------------------------------------------------- sampling


def sample_for_review(labels: pd.DataFrame, cells: pd.DataFrame, n: int, seed: int = 0,
                      exclude_splits: Iterable[str] = ("holdout",)) -> pd.DataFrame:
    """Stratified sample (§6.5): equal shares of positive, negative and unknown where available,
    spread over CV blocks; items flagged needs_review are taken first within their stratum.
    Unknowns with no evidence and no rain are the bulk and the least informative, so they only
    fill what the other strata can't."""
    pool = labels[~labels.split.isin(list(exclude_splits)) & labels.split.notna()].merge(
        cells[["cell_id", "cv_block", "centroid_lat", "centroid_lon"]], on="cell_id")
    pool = pool.assign(state=pool.label.astype("string").fillna("unknown"))
    informative = (pool.state != "unknown") | (pool.evidence_ids != "") | pool.observed_rain_mm.notna()
    rng = np.random.default_rng(seed)
    pool = pool.assign(_r=rng.random(len(pool)), _info=informative)
    per_state = {s: n // 3 for s in ("1", "0", "unknown")}
    per_state["unknown"] += n - sum(per_state.values())
    picked = []
    for state, k in per_state.items():
        s = pool[pool.state == state].sort_values(["needs_review", "_info", "_r"], ascending=[False, False, True])
        # round-robin over CV blocks so one area can't fill the stratum
        s = s.assign(_rank=s.groupby("cv_block").cumcount()).sort_values(
            ["needs_review", "_info", "_rank", "_r"], ascending=[False, False, True, True])
        picked.append(s.head(k))
    out = pd.concat(picked)
    short = n - len(out)
    if short > 0:       # a stratum ran out: top up from what's left, informative first
        rest = pool.drop(out.index).sort_values(["_info", "_r"], ascending=[False, True])
        out = pd.concat([out, rest.head(short)])
    out = out.drop(columns=["_r", "_info", "_rank"], errors="ignore").reset_index(drop=True)
    out.insert(0, "review_id", [f"R{i + 1:04d}" for i in range(len(out))])
    return out


def active_learning_sample(labels: pd.DataFrame, cells: pd.DataFrame, n: int, seed: int = 0,
                           model_p: Optional[pd.Series] = None, max_per_window: int = 3,
                           exclude_splits: Iterable[str] = ("holdout",)) -> pd.DataFrame:
    """Active learning (slides; D-029): send reviewers the cell-windows a label would help most.
    Priority is the larger of (a) the label model's uncertainty, 1 - |2p - 1|, and (b) how far the
    trained model's probability is from the weak label, where model_p is given. Evidence labels and
    rows every LF abstained on are skipped. Picks go round-robin over CV blocks with at most
    `max_per_window` per issue window, so one storm or one area can't fill the batch."""
    pool = labels[~labels.split.isin(list(exclude_splits)) & labels.split.notna()].merge(
        cells[["cell_id", "cv_block", "centroid_lat", "centroid_lon"]], on="cell_id")
    if "label_source" in pool:
        pool = pool[pool.label_source == "weak"]
    lp = pd.to_numeric(pool.get("label_prob", pd.Series(np.nan, index=pool.index)), errors="coerce")
    pool = pool[lp.notna()].assign(label_prob=lp[lp.notna()])
    unc = 1 - (2 * pool.label_prob - 1).abs()
    if model_p is not None:
        mp = model_p.reindex(pd.MultiIndex.from_frame(pool[["cell_id", "window_start"]])).to_numpy(dtype=float)
        dis = np.abs(np.nan_to_num(mp, nan=pool.label_prob.to_numpy()) - pool.label.astype(float).to_numpy())
        unc = np.maximum(unc.to_numpy(), dis)
        pool = pool.assign(model_p=mp)
    rng = np.random.default_rng(seed)
    pool = pool.assign(priority=np.round(np.asarray(unc, dtype=float), 3), _r=rng.random(len(pool)))
    pool = pool.sort_values(["priority", "_r"], ascending=[False, True])
    pool = pool[pool.groupby("window_start").cumcount() < max_per_window]
    pool = pool.assign(_rank=pool.groupby("cv_block").cumcount()).sort_values(["_rank", "priority", "_r"],
                                                                               ascending=[True, False, True])
    out = pool.head(n).drop(columns=["_r", "_rank"]).reset_index(drop=True)
    out.insert(0, "review_id", [f"A{i + 1:04d}" for i in range(len(out))])
    return out


def reviewer_sheet(sample: pd.DataFrame, evidence: pd.DataFrame, seed: int) -> pd.DataFrame:
    """The blind sheet: evidence and rain shown, protocol label hidden, order shuffled per reviewer."""
    ev = evidence[evidence.cell_id.notna()].reset_index(drop=True)
    def describe(ids: str) -> str:
        if not ids:
            return ""
        parts = []
        for i in map(int, ids.split(",")):
            r = ev.loc[i]
            parts.append(f"[{r.source_name}, {r.quality}, severity {r.severity}] {r.place_text} — {r.url}")
        return " | ".join(parts)
    sheet = pd.DataFrame({
        "review_id": sample.review_id,
        "hazard": sample.hazard,
        "cell_id": sample.cell_id,
        "window_start_lagos": sample.window_start.dt.tz_convert(LAGOS).dt.strftime("%Y-%m-%d %H:%M"),
        "window_end_lagos": sample.window_end.dt.tz_convert(LAGOS).dt.strftime("%Y-%m-%d %H:%M"),
        "map_link": [f"https://www.openstreetmap.org/?mlat={a:.5f}&mlon={b:.5f}#map=16/{a:.5f}/{b:.5f}"
                     for a, b in zip(sample.centroid_lat, sample.centroid_lon)],
        "observed_rain_mm": sample.observed_rain_mm.round(1),
        "evidence": sample.evidence_ids.map(describe),
    })
    for c in FILL:
        sheet[c] = ""
    return sheet.sample(frac=1, random_state=seed).reset_index(drop=True)[SHEET_COLUMNS]


# ---------------------------------------------------------------- returned sheets


def read_reviews(sheet: pd.DataFrame, source: str = "") -> Tuple[pd.DataFrame, List[str]]:
    """Check one returned sheet. Returns (valid rows, problems); rows with problems are left out."""
    missing = [c for c in ("review_id", *FILL) if c not in sheet.columns]
    if missing:
        return sheet.iloc[0:0], [f"{source}: missing columns {missing}"]
    s = sheet.fillna("").astype(str).apply(lambda c: c.str.strip())
    problems, ok = [], []
    for i, r in s.iterrows():
        where = f"{source} row {i + 2} ({r.review_id})"
        errs = []
        if r.label not in LABELS:
            errs.append(f"label must be one of {list(LABELS)}")
        if r.label == "0" and r.negative_basis not in BASES:
            errs.append(f"a 0 needs negative_basis, one of {list(BASES)}")
        if r.label != "0" and r.negative_basis:
            errs.append("negative_basis is only for a 0")
        if not r.reviewer:
            errs.append("reviewer code is empty")
        if not r.rationale:
            errs.append("write a one-line rationale")
        problems += [f"{where}: {e}" for e in errs]
        if not errs:
            ok.append(i)
    out = s.loc[ok, ["review_id", *FILL]]
    if out.review_id.duplicated().any():
        problems.append(f"{source}: review_id repeated: {sorted(out.review_id[out.review_id.duplicated()])}")
    return out, problems


def cohen_kappa(a: Sequence[str], b: Sequence[str], categories: Sequence[str] = LABELS) -> float:
    """Cohen's kappa = (p_o - p_e) / (1 - p_e). NaN when chance agreement is total."""
    a, b = list(a), list(b)
    n = len(a)
    if n == 0:
        return float("nan")
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum((a.count(c) / n) * (b.count(c) / n) for c in categories)
    return float("nan") if pe == 1 else (po - pe) / (1 - pe)


def agreement(r1: pd.DataFrame, r2: pd.DataFrame) -> Tuple[Dict[str, float], pd.DataFrame]:
    """Kappa on the three states, and on known-only items (both said 0 or 1), plus the
    disagreements for the third reviewer."""
    m = r1.merge(r2, on="review_id", suffixes=("_1", "_2"))
    known = m[m.label_1.isin(["0", "1"]) & m.label_2.isin(["0", "1"])]
    stats = {
        "items_both_reviewed": len(m),
        "observed_agreement": float((m.label_1 == m.label_2).mean()) if len(m) else float("nan"),
        "kappa_three_state": cohen_kappa(m.label_1, m.label_2),
        "items_both_known": len(known),
        "kappa_known_only": cohen_kappa(known.label_1, known.label_2, ("0", "1")),
    }
    dis = m[m.label_1 != m.label_2][["review_id", "label_1", "rationale_1", "label_2", "rationale_2"]].copy()
    for c in FILL:
        dis[c] = ""
    return stats, dis


def reviewed_set(sample: pd.DataFrame, r1: pd.DataFrame, r2: pd.DataFrame,
                 adjudicated: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """Agreed labels, then the third reviewer's decisions for the disagreements. Items still
    unresolved are kept with label NA and resolution 'pending'."""
    m = r1.merge(r2, on="review_id", suffixes=("_1", "_2"))
    m["final"] = m.label_1.where(m.label_1 == m.label_2)
    m["basis"] = m.negative_basis_1.where(m.label_1 == m.label_2)
    m["resolution"] = np.where(m.label_1 == m.label_2, "agreed", "pending")
    if adjudicated is not None and len(adjudicated):
        adj = adjudicated.set_index("review_id")
        pend = m.resolution.eq("pending") & m.review_id.isin(adj.index)
        m.loc[pend, "final"] = m.loc[pend, "review_id"].map(adj.label)
        m.loc[pend, "basis"] = m.loc[pend, "review_id"].map(adj.negative_basis)
        m.loc[pend, "resolution"] = "adjudicated"
    out = sample.merge(m[["review_id", "final", "basis", "resolution"]], on="review_id", how="inner")
    out["reviewed_label"] = out.final.map({"1": 1, "0": 0}).astype("Int64")   # 'unknown' stays NA
    out["reviewed_basis"] = out.basis.replace("", None)
    out["reviewed_at"] = datetime.now(timezone.utc).isoformat()
    return out.drop(columns=["final", "basis"])
