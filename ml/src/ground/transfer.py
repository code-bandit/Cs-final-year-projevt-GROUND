"""Transfer test: the frozen pilot models on the rest of Lagos State (docs/transfer_protocol.md).

Nothing here refits, recalibrates or re-thresholds a model. The pipeline's own steps are reused with
the workspace switched to ml/data_transfer/ and configs/transfer/, so no pilot file is written.

  export GROUND_HOLDOUT_UNLOCK=evaluation-protocol-frozen     # the season is the hold-out season
  python -m ground.transfer grid          cells of Lagos State minus the pilot, and the forecast lattice
  python -m ground.transfer weather       forecasts on the 0.05° lattice (deviation 1)
  python -m ground.transfer heatobs       ERA5-Land heat on the same lattice (labels only)
  python -m ground.transfer rainfall      IMERG Early (features) and Late (labels)
  python -m ground.transfer terrain       FABDEM terrain features
  python -m ground.transfer osm           OSM as of 2026-03-31, in ~0.03° tiles touching Lagos (deviation 2)
  python -m ground.transfer built         built-environment features and the cell graph
  python -m ground.transfer features      window features and the model table
  python -m ground.transfer labels        flood (weak, pilot-fitted) and heat (pilot danger level) labels
  python -m ground.transfer check         checks the scoring code on the pilot's development season
  python -m ground.transfer score         reports/transfer/transfer.md
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd
from scipy import sparse

from ground import pipeline as P
from ground.config import load_experiment
from ground.evaluation import checks, splits
from ground.ingest import openmeteo

PILOT_DATA = P.DATA
PILOT_CONFIGS = P.CONFIGS
PILOT_REPORTS = P.REPORTS
T_DATA = P.ROOT / "data_transfer"
T_CONFIGS = P.CONFIGS / "transfer"
T_REPORTS = P.REPORTS / "transfer"
LATTICE_DEG = 0.05
OSM_TILE_DEG = 0.03
TRAIN = (date(2024, 1, 1), date(2025, 12, 31))     # the range the pilot labels and tables were built for
BANDS = [(0, 5, "under 5 km"), (5, 20, "5-20 km"), (20, 1e9, "over 20 km")]


def workspace():
    """Point the pipeline's module paths at the transfer workspace. Every pipeline step reads these
    names at call time, so nothing it writes can land in the pilot's folders."""
    P.DATA, P.CONFIGS, P.REPORTS = T_DATA, T_CONFIGS, T_REPORTS
    P.CELLS = T_DATA / "processed" / "cells.parquet"
    P.osm_elements = osm_elements
    T_REPORTS.mkdir(parents=True, exist_ok=True)
    return load_experiment(T_CONFIGS / "experiment.yaml")


def holdout_range(exp):
    return exp.splits.holdout


def lattice_path() -> Path:
    return T_DATA / "processed" / "lattice.parquet"


# ---------------------------------------------------------------- grid

def step_grid(exp) -> pd.DataFrame:
    cells = P.step_grid(exp)
    pilot = pd.read_parquet(PILOT_DATA / "processed" / "cells.parquet")
    cells = cells[~cells.cell_id.isin(pilot.cell_id)].reset_index(drop=True)
    lat_i = np.rint(cells.centroid_lat / LATTICE_DEG).astype(int)
    lon_i = np.rint(cells.centroid_lon / LATTICE_DEG).astype(int)
    cells["lattice_id"] = [f"L{a * LATTICE_DEG:.2f}_{b * LATTICE_DEG:.2f}" for a, b in zip(lat_i, lon_i)]
    cells["pilot_km"] = nearest_km(cells, pilot)
    cells.to_parquet(P.CELLS, index=False)
    lat = (cells.assign(lat_i=lat_i, lon_i=lon_i).drop_duplicates("lattice_id")
           [["lattice_id", "lat_i", "lon_i"]].sort_values("lattice_id").reset_index(drop=True))
    lat["centroid_lat"], lat["centroid_lon"] = lat.lat_i * LATTICE_DEG, lat.lon_i * LATTICE_DEG
    lat = lat.rename(columns={"lattice_id": "cell_id"})[["cell_id", "centroid_lat", "centroid_lon"]]
    lat.to_parquet(lattice_path(), index=False)
    print(f"transfer grid: {len(cells)} cells after removing {len(pilot)} pilot cells, "
          f"{cells.cv_block.nunique()} CV blocks, {len(lat)} lattice points")
    return cells


def nearest_km(cells: pd.DataFrame, pilot: pd.DataFrame) -> np.ndarray:
    la1, lo1 = np.radians(cells.centroid_lat.to_numpy())[:, None], np.radians(cells.centroid_lon.to_numpy())[:, None]
    la2, lo2 = np.radians(pilot.centroid_lat.to_numpy())[None, :], np.radians(pilot.centroid_lon.to_numpy())[None, :]
    a = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    return (2 * 6371.0 * np.arcsin(np.sqrt(a))).min(axis=1)


# ---------------------------------------------------------------- forecasts and observed heat on the lattice

def chunks(df: pd.DataFrame, n: int = openmeteo.MAX_LOCATIONS_PER_REQUEST) -> List[pd.DataFrame]:
    return [df.iloc[i:i + n] for i in range(0, len(df), n)]


def step_weather(exp, pause_seconds: float = 65) -> None:
    """step_weather's rule on the lattice: the same variables, models, leads and delay."""
    h0, h1 = holdout_range(exp)
    lat = pd.read_parquet(lattice_path())
    lo, hi = h0 - timedelta(days=exp.max_lead_offset_days), h1 + timedelta(days=2)
    out_dir = P.weather_dir(exp)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache, downloaded = T_DATA / "raw" / "openmeteo", False
    for a, b in P.months(lo, hi):
        path = out_dir / f"{a:%Y%m%d}_{b:%Y%m%d}.parquet"
        parts = []
        for var in exp.forecast_variables:
            for ch in chunks(lat):
                params = openmeteo.build_params(ch.centroid_lat, ch.centroid_lon, a, b, [var],
                                                exp.forecast_models, exp.max_lead_offset_days)
                if not openmeteo.is_cached(params, cache):
                    if downloaded:
                        time.sleep(pause_seconds)
                    downloaded = True
                payload, retrieved = openmeteo.fetch(params, cache, T_DATA / "raw" / "manifest.jsonl",
                                                     P.PROCESSING_VERSION)
                parts.append(openmeteo.parse_response(payload, list(ch.cell_id), [var], exp.forecast_models,
                                                      exp.max_lead_offset_days, exp.publication_delay_hours, retrieved))
        rows = pd.concat(parts, ignore_index=True)
        rows.to_parquet(path, index=False)
        print(f"weather: {a}..{b}: {len(rows):,} values, {rows.value.isna().mean():.1%} null -> {path.name}", flush=True)


def step_heatobs(exp, pause_seconds: float = 65) -> None:
    """step_heatobs on the lattice (ERA5-Land through the Open-Meteo archive). Labels only."""
    from ground.features.heat import stull_wetbulb

    h0, h1 = holdout_range(exp)
    splits.require_holdout_unlocked(exp.splits, True)
    model = str(exp.raw["heat"]["label_source"])
    lat = pd.read_parquet(lattice_path())
    cache, out_dir = T_DATA / "raw" / "openmeteo", P.heatobs_dir(exp)
    out_dir.mkdir(parents=True, exist_ok=True)
    downloaded = False
    for a, b in P.months(h0 - timedelta(days=1), h1 + timedelta(days=1)):
        frames = []
        for ch in chunks(lat):
            params = {"latitude": ",".join(f"{x:.5f}" for x in ch.centroid_lat),
                      "longitude": ",".join(f"{x:.5f}" for x in ch.centroid_lon),
                      "hourly": "temperature_2m,relative_humidity_2m", "models": model,
                      "start_date": a.isoformat(), "end_date": b.isoformat(), "timezone": "GMT"}
            if not openmeteo.is_cached(params, cache):
                if downloaded:
                    time.sleep(pause_seconds)
                downloaded = True
            payload, retrieved = openmeteo.fetch(params, cache, T_DATA / "raw" / "manifest.jsonl", "heatobs-v1",
                                                 url=P.ARCHIVE_URL, provider=f"open-meteo-archive-{model}")
            locs = payload if isinstance(payload, list) else [payload]
            frames += [pd.DataFrame({
                "cell_id": cid,
                "valid_time": pd.to_datetime(loc["hourly"]["time"]).tz_localize("UTC"),
                "temperature_2m": pd.to_numeric(pd.Series(loc["hourly"]["temperature_2m"]), errors="coerce").to_numpy(),
                "relative_humidity_2m": pd.to_numeric(pd.Series(loc["hourly"]["relative_humidity_2m"]), errors="coerce").to_numpy(),
            }) for cid, loc in zip(ch.cell_id, locs)]
        rows = pd.concat(frames, ignore_index=True)
        rows["wetbulb"] = stull_wetbulb(rows.temperature_2m, rows.relative_humidity_2m)
        rows["product"], rows["retrieved_at"] = model, retrieved
        rows.to_parquet(out_dir / f"{a:%Y%m%d}_{b:%Y%m%d}.parquet", index=False)
        print(f"heatobs: {a}..{b}: {len(rows):,} hours, {rows.wetbulb.isna().mean():.1%} missing, "
              f"wet-bulb max {rows.wetbulb.max():.1f} °C", flush=True)


# ---------------------------------------------------------------- OSM in tiles that touch Lagos

def osm_tiles(exp) -> List[tuple]:
    from shapely.geometry import box, shape

    from ground.spatial import grid as grid_mod

    b = float(exp.raw["built"]["bbox_buffer_deg"])
    geom = shape(grid_mod.load_boundary(T_CONFIGS / "boundaries" / "lagos_state.geojson")).buffer(b)
    cells = pd.read_parquet(P.CELLS)
    s, w = cells.centroid_lat.min() - b, cells.centroid_lon.min() - b
    n, e = cells.centroid_lat.max() + b, cells.centroid_lon.max() + b
    ny, nx = int(np.ceil((n - s) / OSM_TILE_DEG)), int(np.ceil((e - w) / OSM_TILE_DEG))
    dy, dx = (n - s) / ny, (e - w) / nx
    tiles = [(s + i * dy, w + j * dx, s + (i + 1) * dy, w + (j + 1) * dx) for i in range(ny) for j in range(nx)]
    return [t for t in tiles if geom.intersects(box(t[1], t[0], t[3], t[2]))]


def osm_elements(exp, snapshot: date, offline: bool = False) -> Dict[str, list]:
    from ground.ingest import osm

    widths = {k: float(v) for k, v in exp.raw["built"]["road_width_m"].items()}
    cache, man = T_DATA / "raw" / "osm", T_DATA / "raw" / "manifest.jsonl"
    # Mirror for this run only (protocol deviation 1): the same dated query, so a cached tile is reused as is.
    if os.environ.get("GROUND_OVERPASS_URL"):
        osm.URL = os.environ["GROUND_OVERPASS_URL"]
        print(f"  Overpass endpoint: {osm.URL}", flush=True)
    tiles, got = osm_tiles(exp), []
    t0 = time.time()
    for k, tb in enumerate(tiles, 1):
        q = osm.query(snapshot, tb, list(widths))
        fresh = not osm.cache_file(q, cache).exists()
        got += osm.elements(osm.fetch(q, cache, man, offline))
        if fresh and (k % 10 == 0 or k == len(tiles)):
            print(f"  OSM tile {k}/{len(tiles)} ({(time.time() - t0) / 60:.0f} min)", flush=True)
    els = osm.split(osm.unique(got), list(widths))
    print("OSM on " + f"{snapshot}: " + ", ".join(f"{len(v):,} {k}" for k, v in els.items()), flush=True)
    return els


# ---------------------------------------------------------------- features on the lattice, then cells

def step_features(exp) -> pd.DataFrame:
    """step_features with the lattice points as locations, then each cell takes its point's row."""
    from ground.features.heat import heat_window_features
    from ground.features.weather import window_features
    from ground.timeutil import issue_times

    h0, h1 = holdout_range(exp)
    cells, lat = pd.read_parquet(P.CELLS), pd.read_parquet(lattice_path())
    issues = issue_times(h0, h1, exp.issue_hour_utc)
    rows = P.load_weather(exp, issues[0], issues[-1] + pd.Timedelta(hours=exp.window_hours))
    times = rows.valid_time.dt.tz_convert(None).to_numpy()
    snaps = []
    for t in issues:
        naive = t.tz_convert(None)
        lo = times.searchsorted(naive.to_datetime64(), side="left")
        hi = times.searchsorted((naive + pd.Timedelta(hours=exp.window_hours)).to_datetime64(), side="left")
        sel = openmeteo.select_for_window(rows.iloc[lo:hi], t, exp.window_hours)
        f = window_features(sel, lat.cell_id, exp.window_hours, exp.forecast_models)
        f = f.merge(heat_window_features(sel, lat.cell_id, exp.window_hours, exp.forecast_models), on="cell_id")
        f["max_available_at"] = f[["max_available_at", "heat_max_available_at"]].max(axis=1)
        f = f.drop(columns="heat_max_available_at")
        f["issue_time"] = t
        snaps.append(f)
    lf = pd.concat(snaps, ignore_index=True).rename(columns={"cell_id": "lattice_id"})
    df = cells[["cell_id", "lattice_id"]].merge(lf, on="lattice_id", how="left").drop(columns="lattice_id")
    df["window_start"] = df.issue_time
    df["window_end"] = df.issue_time + pd.Timedelta(hours=exp.window_hours)
    df["split"] = splits.assign(df, exp.splits)
    df["feature_version"] = P.FEATURE_VERSION
    splits.require_holdout_unlocked(exp.splits, True)
    problems = checks.available_at(df[df.max_available_at.notna()])
    if problems:
        raise checks.LeakageError("; ".join(problems))
    out = T_DATA / "processed" / f"features_{P.FEATURE_VERSION}_{h0:%Y%m%d}_{h1:%Y%m%d}.parquet"
    df.to_parquet(out, index=False)
    print(f"features: {len(df):,} cell-windows from {lat.shape[0]} lattice points -> {out.name}")
    return df


def table_path(exp) -> Path:
    h0, h1 = holdout_range(exp)
    return T_DATA / "processed" / f"model_table_{P.FEATURE_VERSION}_{h0:%Y%m%d}_{h1:%Y%m%d}.parquet"


# ---------------------------------------------------------------- labels

def flood_labels(exp, table: pd.DataFrame, pilot_data: Path) -> pd.DataFrame:
    """As holdout_flood_labels: protocol rules on observed rain, then the label model fitted on the
    pilot's training rows only (pilot cut-offs and prior), applied to the new windows."""
    from ground.labels import review, weak

    windows = table[["cell_id", "window_start", "window_end", "split"]]
    window_rain = P.label_window_rain(exp, sorted(windows.window_start.unique()))
    if window_rain is None:
        raise SystemExit("no observed label rain: run the rainfall step")
    hold = review.protocol_labels(windows, [], P.protocol_config(exp), window_rain, {})
    hold = hold[hold.split != "train"]
    train = pd.read_parquet(pilot_data / "processed" / f"labels_flood_{exp.protocol_version}_{TRAIN[0]:%Y%m%d}_{TRAIN[1]:%Y%m%d}.parquet")
    train = train[train.split == "train"]
    train = train.drop(columns=["label", "label_prob", "label_source"] + weak.LF_NAMES).rename(columns={"protocol_label": "label"})
    both = pd.concat([train, hold], ignore_index=True)
    cols = ["cell_id", "phy_low_hand_frac", "built_impervious_frac", "phy_hand_median"]
    pilot_static = pd.read_parquet(pilot_data / "processed" / f"model_table_{P.FEATURE_VERSION}_{TRAIN[0]:%Y%m%d}_{TRAIN[1]:%Y%m%d}.parquet", columns=cols)
    static = pd.concat([pilot_static, table[cols]]).drop_duplicates("cell_id")
    df = both.rename(columns={"label": "protocol_label"}).merge(static, on="cell_id", how="left", validate="many_to_one")
    out, summary = weak.apply(df, weak.config_from(exp.raw), df.split == "train")
    out = out[out.cell_id.isin(set(windows.cell_id)) & (out.split == windows.split.iloc[0])]
    out["label"] = out.label.astype("Float64")
    out.attrs["weak"] = {k: float(v) for k, v in summary.attrs.items()}
    return out[["cell_id", "window_start", "label", "observed_rain_mm", "rain_product", "label_source"]]


def heat_labels(exp, table: pd.DataFrame, pilot_data: Path, lattice_of: "pd.Series | None") -> pd.DataFrame:
    """Observed ERA5-Land wet-bulb maximum per window against the pilot's training danger level."""
    from ground.features.heat import window_wetbulb_for_labels
    from ground.labels import heat as heat_lab

    tr = pd.read_parquet(pilot_data / "processed" / f"labels_heat_{exp.protocol_version}_{TRAIN[0]:%Y%m%d}_{TRAIN[1]:%Y%m%d}.parquet")
    hcfg = exp.raw["heat"]
    level = heat_lab.danger_level(tr.loc[tr.split == "train", "obs_twb_max"],
                                  hcfg.get("danger_wetbulb_c"), hcfg.get("danger_wetbulb_percentile"))
    obs = pd.concat([pd.read_parquet(f) for f in sorted(P.heatobs_dir(exp).glob("*.parquet"))], ignore_index=True)
    obs = obs.drop_duplicates(["cell_id", "valid_time"])
    w = table[["cell_id", "window_start", "window_end", "split"]].copy()
    w["loc"] = w.cell_id.map(lattice_of) if lattice_of is not None else w.cell_id
    locs = w.drop_duplicates(["loc", "window_start"])
    parts = []
    for (ws, we), g in locs.groupby(["window_start", "window_end"]):
        o = obs[(obs.valid_time >= ws) & (obs.valid_time < we)]
        r = window_wetbulb_for_labels(o, ws, we) if len(o) else pd.DataFrame(columns=["obs_twb_max", "obs_tmax"])
        parts.append(g[["loc", "window_start"]].merge(r[["obs_twb_max"]], left_on="loc", right_index=True, how="left"))
    per_loc = pd.concat(parts, ignore_index=True)
    w = w.merge(per_loc, on=["loc", "window_start"], how="left")
    lab = heat_lab.heat_labels(w.drop(columns=["loc", "window_end"]), level)
    lab.attrs["level"] = level
    return lab[["cell_id", "window_start", "label", "obs_twb_max"]]


def step_labels(exp) -> None:
    table = pd.read_parquet(table_path(exp))
    table = table[table.split == "holdout"]
    cells = pd.read_parquet(P.CELLS)
    fl = flood_labels(exp, table, PILOT_DATA)
    hl = heat_labels(exp, table, PILOT_DATA, cells.set_index("cell_id").lattice_id)
    fl.to_parquet(T_DATA / "processed" / "labels_flood_transfer.parquet", index=False)
    hl.to_parquet(T_DATA / "processed" / "labels_heat_transfer.parquet", index=False)
    (T_DATA / "processed" / "labels_meta.json").write_text(json.dumps(
        {"weak": fl.attrs.get("weak"), "heat_level": hl.attrs["level"]}, indent=2))
    for name, l in (("flood", fl), ("heat", hl)):
        print(f"{name} labels: positive {int((l.label == 1).sum()):,}, negative {int((l.label == 0).sum()):,}, "
              f"unknown {int(l.label.isna().sum()):,}")


# ---------------------------------------------------------------- scoring

def sparse_adjacency(edges: pd.DataFrame, cell_ids, kind: str) -> sparse.csr_matrix:
    """graph.adjacency as a sparse matrix: A[v, u] = share of v's incoming weight from u."""
    idx = {c: i for i, c in enumerate(cell_ids)}
    e = edges[(edges.kind == kind) & edges.src.isin(idx) & edges.dst.isin(idx)]
    A = sparse.csr_matrix((e.weight.to_numpy(float), (e.dst.map(idx).to_numpy(), e.src.map(idx).to_numpy())),
                          shape=(len(idx), len(idx)))          # duplicates are summed, as in graph.adjacency
    rs = np.asarray(A.sum(axis=1)).ravel()
    inv = np.divide(1.0, rs, out=np.zeros_like(rs), where=rs > 0)
    return sparse.diags(inv) @ A


def _prop(A: sparse.csr_matrix, X: np.ndarray) -> np.ndarray:
    """einsum('nm,tmf->tnf', A, X) with a sparse A."""
    T, N, F = X.shape
    Y = A @ X.transpose(1, 0, 2).reshape(N, T * F)
    return np.asarray(Y).reshape(N, T, F).transpose(1, 0, 2)


def gnn_proba(m, df: pd.DataFrame, Ad, Ar, cell_ids) -> np.ndarray:
    """models.gnn.forward with the frozen weights and preprocessing on another graph."""
    from ground.models import gnn as gnn_mod

    X, days = gnn_mod.to_tensor(df, m.features, cell_ids, m.prep)
    p = m.params
    P1 = X @ p["Ws1"] + _prop(Ad, X) @ p["Wd1"] + _prop(Ar, X) @ p["Wr1"] + p["b1"]
    H = np.maximum(P1, 0.0)
    z = H @ p["ws2"] + _prop(Ad, H) @ p["wd2"] + _prop(Ar, H) @ p["wr2"] + p["b2"][0]
    prob = gnn_mod._sigmoid(z)
    di = {d: i for i, d in enumerate(days)}
    ci = {c: i for i, c in enumerate(cell_ids)}
    return np.array([prob[di[t], ci[c]] for t, c in zip(df.issue_time, df.cell_id)])


def frozen_models(hazard: str) -> Dict[str, object]:
    import joblib

    from ground.ingest import manifest

    art = P.ROOT.parent / "artifacts"
    want = json.loads((PILOT_REPORTS / "holdout_artifacts.json").read_text())
    changed = [n for n, h in want.items() if manifest.sha256_file(art / n) != h]
    if changed:
        raise SystemExit(f"artifacts changed since the freeze: {changed}")
    out = {"baseline": json.loads((art / f"baseline_{hazard}_{P.FEATURE_VERSION}.json").read_text())}
    for name in P.FROZEN_MODELS[1:]:
        kind, fs = name.split("_")
        out[name] = joblib.load(art / f"{kind}_{hazard}_{fs}_{P.FEATURE_VERSION}.joblib")
    out["conformal"] = joblib.load(art / f"conformal_stack_{hazard}_{P.FEATURE_VERSION}.joblib")
    return out


def predictions(models: Dict[str, object], known: pd.DataFrame, graph) -> Dict[str, np.ndarray]:
    """Every frozen model's probability for each row; graph = (Ad, Ar, cell_ids) or None for the
    models' own (pilot) graph."""
    from ground.models import baseline as baseline_mod

    probs = {}
    for name in P.FROZEN_MODELS[1:]:
        m = models[name]
        if name == "gnn_all" and graph is not None:
            probs[name] = gnn_proba(m, known, *graph)
        elif name == "stack_all" and graph is not None:
            base = {"lgbm": m.lgbm.predict_proba(known), "gnn": gnn_proba(m.gnn, known, *graph)}
            probs[name] = m.meta.combine(base)
        else:
            probs[name] = np.asarray(m.predict_proba(known), float)
    return probs


def score_hazard(hazard: str, known: pd.DataFrame, models, probs, n_boot: int, rainy_mm) -> dict:
    from ground.evaluation import metrics
    from ground.models import baseline as baseline_mod, conformal

    y = known.label.astype(int).to_numpy()
    bl = baseline_mod.RuleBaseline(**{k: v for k, v in models["baseline"].items()
                                      if k in baseline_mod.RuleBaseline.__dataclass_fields__})
    rule = "rule baseline (fixed thresholds)"
    probs = {rule: known[baseline_mod.SCORE[hazard]].to_numpy(float), **probs}
    decisions = {rule: bl.predict(known).to_numpy()}
    for name in P.FROZEN_MODELS[1:]:
        decisions[f"{name} @ dev threshold"] = (probs[name] >= float(getattr(models[name], "threshold", 0.5))).astype(int)
    conf = models["conformal"]
    p_cal = conf["calibrator"].transform(probs["stack_all"])
    probs["stack_all calibrated"] = p_cal
    cp = conf["conformal"]
    lvl = cp.levels(p_cal).to_numpy()
    decisions["stack + conformal: Warning only"] = (lvl == "Warning").astype(int)
    decisions["stack + conformal: Watch or Warning"] = (lvl != "No alert").astype(int)

    rank = pd.DataFrame([{"model": k, "pr_auc": metrics.average_precision(y, p),
                          "pr_auc/prevalence": metrics.average_precision(y, p) / y.mean(),
                          "brier": metrics.brier(y, p) if not k.startswith("rule") else float("nan"),
                          "ece": metrics.ece(y, p) if not k.startswith("rule") else float("nan")}
                         for k, p in probs.items()])
    clusters = (known.cv_block.astype(str) + "|" + pd.to_datetime(known.window_start).dt.strftime("%G-%V")).to_numpy()
    boots = P._cluster_boot(y, probs, clusters, n_boot)
    q = lambda v, a: float(np.quantile(v, a)) if len(v) else float("nan")
    rank["pr_auc_95ci"] = [f"{q(boots[k], .025):.3f}-{q(boots[k], .975):.3f}" for k in probs]
    diffs = []
    for a, b in (("stack_all", rule), ("stack_all", "lgbm_all"), ("lgbm_all", "lgbm_weather"), ("stack_all", "logreg_all")):
        d = boots[a] - boots[b]
        diffs.append({"comparison": f"{a} − {b}", "mean_diff": float(np.mean(d)) if len(d) else float("nan"),
                      "ci_low": q(d, .025), "ci_high": q(d, .975),
                      "share_above_0": float((d > 0).mean()) if len(d) else float("nan"), "resamples": len(d)})
    strata = [("all known windows", np.ones(len(y), bool))]
    if hazard == "flood" and rainy_mm is not None:
        strata.append((f"rainy windows (>= {rainy_mm:g} mm)", (known.observed_rain_mm >= rainy_mm).to_numpy()))
    dec_rows = []
    for sname, mask in strata:
        for name, yhat in decisions.items():
            sc = metrics.binary_scores(y[mask], yhat[mask])
            dec_rows.append({"stratum": sname, "decision rule": name, **metrics.confusion(y[mask], yhat[mask]),
                             **{k: sc[k] for k in ("precision", "pod", "far", "csi", "f1")}})
    cov = conformal.coverage(cp, p_cal, y)
    levels = pd.Series(lvl).value_counts().reindex(list(conformal.LEVELS), fill_value=0)
    bands = []
    for lo, hi, name in BANDS:
        m = ((known.pilot_km >= lo) & (known.pilot_km < hi)).to_numpy()
        yy = y[m]
        row = {"distance from pilot": name, "cells": int(known.cell_id[m].nunique()), "windows": int(m.sum()),
               "positives": int(yy.sum())}
        if 0 < yy.sum() < len(yy):
            c = conformal.coverage(cp, p_cal[m], yy).set_index(cov.columns[0])
            row.update({"prevalence": float(yy.mean()), "stack_pr_auc": metrics.average_precision(yy, probs["stack_all"][m]),
                        "rule_pr_auc": metrics.average_precision(yy, probs[rule][m]),
                        "ece_calibrated": metrics.ece(yy, p_cal[m]),
                        "coverage_impact": float(c.coverage.iloc[0]), "coverage_no_impact": float(c.coverage.iloc[1])})
        bands.append(row)
    return {"y": y, "rank": rank, "diffs": pd.DataFrame(diffs), "decisions": pd.DataFrame(dec_rows), "coverage": cov,
            "levels": levels, "bands": pd.DataFrame(bands)}


def input_shift(table: pd.DataFrame) -> pd.DataFrame:
    from ground.features import table as tmod

    pilot = pd.read_parquet(PILOT_DATA / "processed" / f"model_table_{P.FEATURE_VERSION}_{TRAIN[0]:%Y%m%d}_{TRAIN[1]:%Y%m%d}.parquet")
    pilot = pilot[pilot.split == "train"]
    rows = []
    for f in tmod.FEATURES:
        v = table[f].dropna()
        lo, hi = pilot[f].min(), pilot[f].max()
        rows.append({"feature": f, "pilot_train_min": lo, "pilot_train_max": hi,
                     "new_area_median": float(v.median()) if len(v) else float("nan"),
                     "share_outside_pilot_range": float(((v < lo) | (v > hi)).mean()) if len(v) else float("nan")})
    return pd.DataFrame(rows)


def step_check(exp) -> None:
    """Before the new area is scored, on the pilot's development season (read-only):
    (1) the sparse GNN reproduces the frozen GNN's own probabilities;
    (2) this module's labels and scoring reproduce reports/holdout_rehearsal.json, which
        step_holdout --rehearsal made from the same models and season."""
    from ground.models import baseline as baseline_mod

    pilot_exp = load_experiment(PILOT_CONFIGS / "experiment.yaml")
    saved = (P.DATA, P.CELLS)
    P.DATA, P.CELLS = PILOT_DATA, PILOT_DATA / "processed" / "cells.parquet"      # reads only
    try:
        tab = pd.read_parquet(PILOT_DATA / "processed" / f"model_table_{P.FEATURE_VERSION}_{TRAIN[0]:%Y%m%d}_{TRAIN[1]:%Y%m%d}.parquet")
        dev = tab[tab.split == "development"]
        labs = {"flood": flood_labels(pilot_exp, dev, PILOT_DATA), "heat": heat_labels(pilot_exp, dev, PILOT_DATA, None)}
    finally:
        P.DATA, P.CELLS = saved
    reh = json.loads((PILOT_REPORTS / "holdout_rehearsal.json").read_text())
    lines = ["# Transfer test: code checks on the pilot development season", ""]
    ok = True
    for hazard in ("flood", "heat"):
        models = frozen_models(hazard)
        df = dev.merge(labs[hazard], on=["cell_id", "window_start"], how="left", validate="one_to_one")
        known = df[df.label.notna()].reset_index(drop=True).assign(pilot_km=0.0)
        g, s = models["gnn_all"], models["stack_all"]
        own_g = np.asarray(g.predict_proba(known), float)
        own_s = np.asarray(s.predict_proba(known), float)
        graph_g = (sparse.csr_matrix(g.Ad), sparse.csr_matrix(g.Ar), g.cell_ids)
        mine_g = gnn_proba(g, known, *graph_g)
        mine_s = s.meta.combine({"lgbm": s.lgbm.predict_proba(known),
                                 "gnn": gnn_proba(s.gnn, known, sparse.csr_matrix(s.gnn.Ad), sparse.csr_matrix(s.gnn.Ar), s.gnn.cell_ids)})
        dg, ds = np.abs(own_g - mine_g).max(), np.abs(own_s - mine_s).max()
        pos, neg = int((known.label == 1).sum()), int((known.label == 0).sum())
        lines += [f"## {hazard}", "", f"- labels: {pos} positive, {neg} negative; rehearsal: "
                  + (str(reh[hazard]["counts"]) if "counts" in reh[hazard] else "one class (see holdout_rehearsal.md)"),
                  f"- sparse GNN vs frozen GNN: max |Δp| = {dg:.1e}; stack: {ds:.1e}"]
        ok &= dg < 1e-9 and ds < 1e-9
        if "ranking" in reh[hazard]:
            c = reh[hazard]["counts"]
            ok &= pos == c["positives"] and neg == c["negatives"]
            probs = {name: np.asarray(models[name].predict_proba(known), float) for name in P.FROZEN_MODELS[1:]}
            r = score_hazard(hazard, known, models, probs, 50, pilot_exp.raw["evaluation"].get("rainy_window_mm"))
            want = {x["model"]: x["pr_auc"] for x in reh[hazard]["ranking"]}
            got = dict(zip(r["rank"].model, r["rank"].pr_auc))
            worst = max(abs(got[k] - v) for k, v in want.items())
            ok &= worst < 1e-9
            lines += [f"- PR-AUC vs rehearsal: largest difference {worst:.1e}",
                      "  " + "; ".join(f"{k} {got[k]:.4f} (rehearsal {v:.4f})" for k, v in want.items())]
        else:
            ok &= pos == 0 and neg == 7975          # holdout_rehearsal.md: 0 positive, 7,975 negative
        lines.append("")
    lines.append("**All checks pass.**" if ok else "**A check failed: do not score the new area.**")
    out = T_REPORTS / "checks.md"
    out.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    if not ok:
        raise SystemExit("checks failed")


def step_score(exp, n_boot: int = 1000) -> Path:
    from ground.evaluation import metrics
    from ground.ingest.audit import md_table

    table = pd.read_parquet(table_path(exp))
    table = table[table.split == "holdout"]
    cells = pd.read_parquet(P.CELLS)
    table = table.merge(cells[["cell_id", "pilot_km"]], on="cell_id", how="left", validate="many_to_one")
    edges = pd.read_parquet(P.graph_path(exp))
    ids = list(cells.cell_id)
    graph = (sparse_adjacency(edges, ids, "drainage"), sparse_adjacency(edges, ids, "road"), ids)
    meta = json.loads((T_DATA / "processed" / "labels_meta.json").read_text())
    rainy_mm = exp.raw["evaluation"].get("rainy_window_mm")
    h0, h1 = holdout_range(exp)
    pilot_ref = json.loads((PILOT_REPORTS / "holdout.json").read_text())
    lines = ["# Transfer test: frozen pilot models on the rest of Lagos State", "",
             f"Protocol: `docs/transfer_protocol.md` (written before any new-area data was downloaded). "
             f"{len(cells):,} cells of Lagos State outside the 55 pilot cells, season {h0} → {h1}. "
             "The models are the frozen hold-out models (hashes checked against `reports/holdout_artifacts.json`); "
             "nothing was refitted, recalibrated or re-thresholded. "
             f"Run {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC.", ""]
    summary = {"cells": len(cells), "graph_edges": edges.kind.value_counts().to_dict()}
    for hazard in ("flood", "heat"):
        lab = pd.read_parquet(T_DATA / "processed" / f"labels_{hazard}_transfer.parquet")
        df = table.merge(lab, on=["cell_id", "window_start"], how="left", validate="one_to_one")
        known = df[df.label.notna()].reset_index(drop=True)
        counts = metrics.counts(df.label)
        lines += [f"## {hazard.capitalize()}", "", f"Labels: {counts}. " + (
            "Flood labels are proxies: the label model fitted on the pilot's training rows, applied to observed "
            "IMERG Late rain, terrain and paving in the new cells." if hazard == "flood" else
            f"Heat labels: ERA5-Land wet-bulb maximum at or above the pilot's training danger level ({meta['heat_level']:.2f} °C)."), ""]
        y = known.label.astype(int).to_numpy()
        if len(y) == 0 or y.min() == y.max():
            lines += ["Only one class among known labels: ranking metrics are not estimable.", ""]
            summary[hazard] = {"counts": counts, "note": "one class"}
            continue
        models = frozen_models(hazard)
        probs = predictions(models, known, graph)
        r = score_hazard(hazard, known, models, probs, n_boot, rainy_mm)
        ref = {x["model"]: x for x in pilot_ref[hazard]["ranking"]}
        cmp_rows = [{"model": m, "pilot hold-out pr_auc": ref[m]["pr_auc"], "new area pr_auc": row.pr_auc,
                     "pilot pr_auc/prevalence": ref[m]["pr_auc/prevalence"], "new area pr_auc/prevalence": row["pr_auc/prevalence"],
                     "pilot ece": ref[m]["ece"], "new area ece": row.ece}
                    for _, row in r["rank"].iterrows() for m in [row.model] if m in ref]
        lines += ["### Ranking and probability quality", "", md_table(r["rank"].round(4)),
                  "Against the pilot hold-out (same models, same season):", "", md_table(pd.DataFrame(cmp_rows).round(4)),
                  f"Paired differences in PR-AUC (bootstrap over spatial block × ISO week, {n_boot} resamples):", "",
                  md_table(r["diffs"].round(4)),
                  "### Decisions: fixed thresholds vs conformal levels", "", md_table(r["decisions"].round(4)),
                  "### Conformal coverage (target 1 − α per class)", "",
                  md_table(r["coverage"], ["coverage", "ci_low", "ci_high", "target"]),
                  f"Mean set size {r['coverage'].attrs['mean_set_size']:.2f}; empty-set rate {r['coverage'].attrs['empty_set_rate']:.1%}. "
                  "Levels issued: " + ", ".join(f"{k} {v}" for k, v in r["levels"].items()) + ".", "",
                  "### By distance from the pilot", "", md_table(r["bands"].round(4)), ""]
        summary[hazard] = {"counts": counts, "ranking": r["rank"].to_dict("records"), "pilot_comparison": cmp_rows,
                           "differences": r["diffs"].to_dict("records"), "decisions": r["decisions"].to_dict("records"),
                           "coverage": r["coverage"].to_dict("records"), "levels": r["levels"].to_dict(),
                           "bands": r["bands"].to_dict("records")}
    shift = input_shift(table)
    lines += ["## Input shift", "", "Share of new-area values outside the range seen in the pilot's training season "
              "(describes the shift; not a success measure).", "", md_table(shift.round(4)), ""]
    summary["input_shift"] = shift.to_dict("records")
    out = T_REPORTS / "transfer.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf8")
    (T_REPORTS / "transfer.json").write_text(json.dumps(summary, indent=2, default=str))
    print("\n".join(lines))
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["grid", "weather", "heatobs", "rainfall", "terrain", "osm", "built",
                                     "features", "labels", "check", "score"])
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--pause", type=float, default=180, help="seconds between Open-Meteo downloads (hourly limit)")
    a = ap.parse_args(argv)
    exp = workspace()
    h0, h1 = holdout_range(exp)
    if a.step == "grid":
        step_grid(exp)
    elif a.step == "weather":
        step_weather(exp, a.pause)
    elif a.step == "heatobs":
        step_heatobs(exp, a.pause)
    elif a.step == "rainfall":
        for product in (exp.feature_rain_product, *P.label_rain_products(exp)):
            if product == "imerg-final":
                continue                    # Final ends 2025-09-30 (D-025); 2026 labels use Late
            P.step_rainfall(exp, h0, h1, product, include_holdout=True)
    elif a.step == "terrain":
        P.step_terrain(exp)
    elif a.step == "osm":
        osm_elements(exp, date.fromisoformat(str(exp.raw["built"]["snapshot_date"])))
    elif a.step == "built":
        P.step_built(exp, offline=True)
        P.step_graph(exp, offline=True)
    elif a.step == "features":
        step_features(exp)
        P.step_table(exp, h0, h1)
    elif a.step == "labels":
        step_labels(exp)
    elif a.step == "check":
        step_check(exp)
    elif a.step == "score":
        step_score(exp, a.boot)


if __name__ == "__main__":
    main()
