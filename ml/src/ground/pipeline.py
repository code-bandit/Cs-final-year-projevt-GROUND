"""Phase 1 pipeline, one step per command. Run from ml/:

  python -m ground.pipeline grid
  python -m ground.pipeline weather  --start 2024-06-01 --end 2024-06-30
  python -m ground.pipeline features --start 2024-06-01 --end 2024-06-30
  python -m ground.pipeline terrain  [--dem cop30]
  python -m ground.pipeline rainfall --start 2024-06-01 --end 2024-06-30 [--product imerg-final]
  python -m ground.pipeline heatobs  --start 2024-06-01 --end 2024-06-30   observed heat (ERA5), labels only
  python -m ground.pipeline table    --start 2024-01-01 --end 2025-12-31   model-ready table + configs/feature_spec.json
  python -m ground.pipeline labels   --start 2024-01-01 --end 2025-12-31   protocol v1 flood labels + counts
  python -m ground.pipeline review-sample --start ... --end ... --n 300 --reviewers OC AD
  python -m ground.pipeline review-check --batch <folder under data/review>
  python -m ground.pipeline baseline --start 2024-01-01 --end 2025-12-31 [--hazard heat]   rule baseline
  python -m ground.pipeline logreg   --start 2024-01-01 --end 2025-12-31   logistic regression, weather vs all
  python -m ground.pipeline lgbm     --start 2024-01-01 --end 2025-12-31   monotonic LightGBM, weather vs all
  python -m ground.pipeline graph                     drainage + road edges between cells (stored inputs)
  python -m ground.pipeline gnn      --start 2024-01-01 --end 2025-12-31   GNN, weather vs all
  python -m ground.pipeline stack    --start 2024-01-01 --end 2025-12-31   LightGBM + GNN, meta-learner on OOF
  python -m ground.pipeline conformal --start 2024-01-01 --end 2025-12-31 [--model stack]   calibration + sets
  python -m ground.pipeline explain  --start 2024-01-01 --end 2025-12-31 [--model stack]   SHAP drivers per alert
  python -m ground.pipeline dashboard-demo --start 2024-01-01 --end 2025-12-31   demo run file for the dashboard
  python -m ground.pipeline predict  --start 2026-12-07 --end 2026-12-07   daily job: run file for the API
  python -m ground.pipeline test-runs --start 2024-01-01 --end 2025-12-31  replay run files for team testing
  python -m ground.pipeline web-search --start 2024-01-19 --end 2025-07-31   news/agency/Nairaland leads for review
  python -m ground.pipeline web-accept                                      accepted web leads -> evidence sheet
  python -m ground.pipeline built    [--date 2024-01-01]  OSM built environment (default: config snapshot)
  python -m ground.pipeline audit    [--no-checksums]     -> reports/data_audit.md
  python -m ground.pipeline rebuild  [--offline]          every step above, train + development only

Every step is idempotent: downloads are cached by query, outputs are overwritten, not appended.
"""
from __future__ import annotations

import argparse
import os
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from ground.config import ExperimentConfig, load_experiment, load_study_area
from ground.evaluation import checks, splits
from ground.features import terrain
from ground.features.heat import heat_window_features
from ground.features.weather import window_features
from ground.ingest import dem, imerg, openmeteo
from ground.spatial import grid
from ground.timeutil import issue_times

ROOT = Path(__file__).resolve().parents[2]          # ml/
CONFIGS = ROOT.parent / "configs"
DATA = ROOT / "data"
CELLS = DATA / "processed" / "cells.parquet"
FEATURE_VERSION = "wx-v2"        # v2 adds forecast heat (D-016)
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
PROCESSING_VERSION = "openmeteo-v1"


def months(start: date, end: date) -> List[Tuple[date, date]]:
    """Calendar-month chunks covering [start, end]."""
    out, cur = [], start
    while cur <= end:
        nxt = (cur.replace(day=1) + timedelta(days=32)).replace(day=1)
        out.append((cur, min(end, nxt - timedelta(days=1))))
        cur = nxt
    return out


def weather_dir(exp: ExperimentConfig) -> Path:
    return DATA / "interim" / "openmeteo" / exp.grid_version


def step_grid(exp: ExperimentConfig) -> pd.DataFrame:
    area = load_study_area(CONFIGS / "study_area.yaml")
    table = grid.cells_table(
        grid.cells_for_geometry(grid.study_area_geometry(area), exp.h3_resolution),
        exp.grid_version, exp.cv_block_resolution,
    )
    CELLS.parent.mkdir(parents=True, exist_ok=True)
    table.to_parquet(CELLS, index=False)
    print(f"grid: {len(table)} cells (res {exp.h3_resolution}), {table.cv_block.nunique()} CV blocks, "
          f"{table.area_km2.sum():.1f} km² -> {CELLS}")
    return table


def step_weather(exp: ExperimentConfig, start: date, end: date, pause_seconds: float = 65,
                 offline: bool = False) -> None:
    """Fetch every forecast value a window issued in [start, end] could need."""
    cells = pd.read_parquet(CELLS)
    if len(cells) > openmeteo.MAX_LOCATIONS_PER_REQUEST:
        raise SystemExit("more cells than one request allows; add location chunking first")
    lo = start - timedelta(days=exp.max_lead_offset_days)
    hi = end + timedelta(days=2)
    out_dir = weather_dir(exp)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache = DATA / "raw" / "openmeteo"
    downloaded = False
    for a, b in months(lo, hi):
        parts = []
        # One request per variable: each is cached on its own, so adding a variable never
        # re-downloads the ones already stored.
        for var in exp.forecast_variables:
            params = openmeteo.build_params(
                cells.centroid_lat, cells.centroid_lon, a, b,
                [var], exp.forecast_models, exp.max_lead_offset_days,
            )
            if not openmeteo.is_cached(params, cache):
                if offline:
                    raise SystemExit(f"offline: {var} forecasts for {a}..{b} are not cached")
                if downloaded:
                    time.sleep(pause_seconds)     # stay under Open-Meteo's per-minute limit
                downloaded = True
            payload, retrieved = openmeteo.fetch(params, cache, DATA / "raw" / "manifest.jsonl", PROCESSING_VERSION)
            parts.append(openmeteo.parse_response(
                payload, list(cells.cell_id), [var], exp.forecast_models,
                exp.max_lead_offset_days, exp.publication_delay_hours, retrieved,
            ))
        rows = pd.concat(parts, ignore_index=True)
        path = out_dir / f"{a:%Y%m%d}_{b:%Y%m%d}.parquet"
        rows.to_parquet(path, index=False)
        nulls = rows.groupby("variable").value.apply(lambda v: f"{v.isna().mean():.0%}").to_dict()
        print(f"weather: {a}..{b}: {len(rows):,} values, null by variable {nulls} -> {path.name}", flush=True)


def heatobs_dir(exp: ExperimentConfig) -> Path:
    return DATA / "interim" / "heatobs" / exp.grid_version


def step_heatobs(exp: ExperimentConfig, start: date, end: date, offline: bool = False,
                 pause_seconds: float = 65, include_holdout: bool = False) -> pd.DataFrame:
    """Observed heat (ERA5 reanalysis via the Open-Meteo archive) for heat labels only (D-016).
    Reanalysis is revised data the system could not have had at issue time: never a feature."""
    from ground.features.heat import stull_wetbulb

    hcfg = exp.raw["heat"]
    model = str(hcfg["label_source"])
    cells = pd.read_parquet(CELLS)
    lo, hi = start - timedelta(days=1), end + timedelta(days=1)
    if hi >= exp.splits.holdout[0]:
        splits.require_holdout_unlocked(exp.splits, include_holdout)
    cache, out_dir = DATA / "raw" / "openmeteo", heatobs_dir(exp)
    out_dir.mkdir(parents=True, exist_ok=True)
    frames, downloaded = [], False
    for a, b in months(lo, hi):
        params = {
            "latitude": ",".join(f"{x:.5f}" for x in cells.centroid_lat),
            "longitude": ",".join(f"{x:.5f}" for x in cells.centroid_lon),
            "hourly": "temperature_2m,relative_humidity_2m", "models": model,
            "start_date": a.isoformat(), "end_date": b.isoformat(), "timezone": "GMT",
        }
        if not openmeteo.is_cached(params, cache):
            if offline:
                raise SystemExit(f"offline: observed heat for {a}..{b} is not cached")
            if downloaded:
                time.sleep(pause_seconds)
            downloaded = True
        payload, retrieved = openmeteo.fetch(params, cache, DATA / "raw" / "manifest.jsonl", "heatobs-v1",
                                             url=ARCHIVE_URL, provider=f"open-meteo-archive-{model}")
        locs = payload if isinstance(payload, list) else [payload]
        rows = pd.concat([pd.DataFrame({
            "cell_id": cid,
            "valid_time": pd.to_datetime(loc["hourly"]["time"]).tz_localize("UTC"),
            "temperature_2m": pd.to_numeric(pd.Series(loc["hourly"]["temperature_2m"]), errors="coerce").to_numpy(),
            "relative_humidity_2m": pd.to_numeric(pd.Series(loc["hourly"]["relative_humidity_2m"]), errors="coerce").to_numpy(),
        }) for cid, loc in zip(cells.cell_id, locs)], ignore_index=True)
        rows["wetbulb"] = stull_wetbulb(rows.temperature_2m, rows.relative_humidity_2m)
        rows["product"], rows["retrieved_at"] = model, retrieved
        rows.to_parquet(out_dir / f"{a:%Y%m%d}_{b:%Y%m%d}.parquet", index=False)
        print(f"heatobs ({model}): {a}..{b}: {len(rows):,} hours, {rows.wetbulb.isna().mean():.1%} missing, "
              f"wet-bulb max {rows.wetbulb.max():.1f} °C", flush=True)
        frames.append(rows)
    return pd.concat(frames, ignore_index=True)


def step_terrain(exp: ExperimentConfig, product: "str | None" = None, offline: bool = False) -> pd.DataFrame:
    tcfg = exp.raw["terrain"]
    product = product or tcfg["dem_product"]
    cfg = terrain.TerrainConfig(buffer_deg=float(tcfg["buffer_deg"]),
                                stream_threshold_km2=float(tcfg["stream_threshold_km2"]),
                                hand_low_m=float(tcfg["hand_low_m"]))
    cells = pd.read_parquet(CELLS)
    b = cfg.buffer_deg
    bounds = (cells.centroid_lon.min() - b, cells.centroid_lat.min() - b,
              cells.centroid_lon.max() + b, cells.centroid_lat.max() + b)
    tiles = [dem.download_tile(product, lat, lon, DATA / "raw" / "dem", DATA / "raw" / "manifest.jsonl", offline)
             for lat, lon in dem.tiles_for_bounds(*bounds)]
    crop_path = DATA / "interim" / "dem" / f"{product}_{exp.grid_version}.tif"
    crop_path.parent.mkdir(parents=True, exist_ok=True)
    terrain.crop(tiles, bounds, crop_path)

    rasters = terrain.compute(crop_path, cfg)
    pixels = terrain.pixel_cells(rasters, exp.h3_resolution, cells.cell_id)
    feats = terrain.cell_features(pixels, cfg)
    feats["dem_product"] = product
    missing = set(cells.cell_id) - set(feats.cell_id)
    if missing:
        raise SystemExit(f"terrain: {len(missing)} cells got no DEM pixels")

    out = DATA / "processed" / f"terrain_{product}_{exp.grid_version}.parquet"
    feats.to_parquet(out, index=False)
    d = feats.describe().T[["min", "50%", "max"]].round(2)
    print(f"terrain ({product}): {len(feats)} cells, {int(feats.n_pixels.median())} pixels per cell -> {out}")
    print(d.drop(index="n_pixels").to_string())
    return feats


def osm_elements(exp: ExperimentConfig, snapshot: date, offline: bool = False) -> Dict[str, list]:
    """OSM as it was on `snapshot` (D-015), split into buildings, roads, parking and drains.
    Cached per tile query, so a second call never downloads."""
    from ground.ingest import osm

    bcfg = exp.raw["built"]
    widths = {k: float(v) for k, v in bcfg["road_width_m"].items()}
    cells = pd.read_parquet(CELLS)
    b = float(bcfg["bbox_buffer_deg"])
    bbox = (cells.centroid_lat.min() - b, cells.centroid_lon.min() - b,
            cells.centroid_lat.max() + b, cells.centroid_lon.max() + b)
    cache, man = DATA / "raw" / "osm", DATA / "raw" / "manifest.jsonl"
    n = int(bcfg.get("tiles_per_side", 4))
    got = []
    for tb in osm.tiles(bbox, n):
        got += osm.elements(osm.fetch(osm.query(snapshot, tb, list(widths)), cache, man, offline))
    els = osm.split(osm.unique(got), list(widths))
    print("OSM on " + f"{snapshot}: " + ", ".join(f"{len(v):,} {k}" for k, v in els.items()))
    return els


def graph_path(exp: ExperimentConfig) -> Path:
    return DATA / "processed" / f"graph_edges_{exp.grid_version}.parquet"


def step_graph(exp: ExperimentConfig, offline: bool = True) -> pd.DataFrame:
    """Cell graph for the GNN (Chapter 3.4): drainage edges from the DEM's flow directions and road
    edges from the dated OSM snapshot. Uses stored inputs only."""
    from ground.spatial import graph

    tcfg = exp.raw["terrain"]
    cfg = terrain.TerrainConfig(buffer_deg=float(tcfg["buffer_deg"]),
                                stream_threshold_km2=float(tcfg["stream_threshold_km2"]),
                                hand_low_m=float(tcfg["hand_low_m"]))
    crop_path = DATA / "interim" / "dem" / f"{tcfg['dem_product']}_{exp.grid_version}.tif"
    if not crop_path.exists():
        raise SystemExit(f"no {crop_path.name}; run the terrain step first")
    cells = pd.read_parquet(CELLS)
    rasters = terrain.compute(crop_path, cfg)
    pixels = terrain.pixel_cells(rasters, exp.h3_resolution, cells.cell_id)
    drain = graph.drainage_edges(rasters.fdir, rasters.acc_km2, pixels)
    snapshot = date.fromisoformat(str(exp.raw["built"]["snapshot_date"]))
    roads = graph.road_edges(osm_elements(exp, snapshot, offline)["roads"], cells.cell_id, exp.h3_resolution)
    edges = pd.concat([drain, roads], ignore_index=True)
    edges["dem_product"], edges["osm_snapshot"] = tcfg["dem_product"], snapshot.isoformat()
    out = graph_path(exp)
    edges.to_parquet(out, index=False)
    print(f"graph: {graph.summary(edges, list(cells.cell_id))} -> {out.name}")
    return edges


def step_gnn(exp: ExperimentConfig, start: date, end: date, hazard: str = "flood",
             feature_sets: Sequence[str] = ("weather", "all")) -> pd.DataFrame:
    """GNN over drainage and road edges (Chapter 3.4), one model per feature set."""
    import json

    import joblib

    from ground.evaluation import metrics
    from ground.ingest.audit import md_table
    from ground.models import gnn
    from ground.spatial import graph

    df = model_frame(exp, start, end, hazard)
    train, dev = df[df.split == "train"], df[df.split == "development"]
    print(f"gnn ({hazard}) train {metrics.counts(train.label)}; development {metrics.counts(dev.label)}")
    if train.label.notna().sum() == 0:
        raise SystemExit(f"{hazard} GNN: no known labels in train. Collect evidence first (Milestone 0-2).")
    problems = checks.fit_cutoff(train[train.label.notna()], hazard_splits(exp, hazard), f"{hazard} GNN")
    if problems:
        raise checks.LeakageError("; ".join(problems))
    if not graph_path(exp).exists():
        raise SystemExit("no graph edges; run the graph step first")
    edges = pd.read_parquet(graph_path(exp))
    cell_ids = list(pd.read_parquet(CELLS).cell_id)
    Ad, Ar = graph.adjacency(edges, cell_ids, "drainage"), graph.adjacency(edges, cell_ids, "road")
    rainy = exp.raw["evaluation"].get("rainy_window_mm")
    reports, art_dir = [], ROOT.parent / "artifacts"
    art_dir.mkdir(parents=True, exist_ok=True)
    for fs in feature_sets:
        try:
            m = gnn.fit(train, Ad, Ar, cell_ids, hazard, fs)
        except ValueError as e:
            raise SystemExit(f"gnn ({hazard}): {e}. Collect evidence first (Milestone 0-2).")
        m.threshold = gnn.choose_threshold(m, dev)
        rep = gnn.evaluate(m, dev, rainy).assign(feature_set=fs)
        reports.append(rep)
        stem = f"gnn_{hazard}_{fs}_{FEATURE_VERSION}"
        joblib.dump(m, art_dir / f"{stem}.joblib")
        (art_dir / f"{stem}.json").write_text(json.dumps({
            "hazard": hazard, "feature_set": fs, "features": m.features, "dropped": m.dropped,
            "hidden": m.hidden, "epochs": m.epochs_run, "best_val_loss": m.best_val_loss,
            "threshold": m.threshold, "feature_version": FEATURE_VERSION, "notes": m.notes}, indent=2))
        out = REPORTS / f"gnn_{hazard}_{fs}.md"
        out.write_text("\n".join([
            f"# GNN: {hazard}, {fs} features", "",
            f"Relational GCN over {graph.summary(edges, cell_ids)}; {m.hidden} hidden units, "
            f"{m.epochs_run} epochs (early stopping on the last fifth of the training season); threshold "
            f"{m.threshold:.3f} chosen on the development season. Not monotonic: the constraints live in LightGBM.",
            "", md_table(rep.drop(columns="feature_set")),
            "Notes: " + ("; ".join(m.notes) or "none")]) + "\n", encoding="utf8")
        print(f"  {fs}: {m.epochs_run} epochs, threshold {m.threshold:.3f} -> {out.name}")
    allrep = pd.concat(reports, ignore_index=True)
    print(allrep.to_string(index=False))
    return allrep


def step_built(exp: ExperimentConfig, snapshot: "date | None" = None, offline: bool = False) -> pd.DataFrame:
    """Built-environment features from OSM as it was on `snapshot` (D-015)."""
    from ground.features import built

    bcfg = exp.raw["built"]
    snapshot = snapshot or date.fromisoformat(str(bcfg["snapshot_date"]))
    if snapshot >= exp.splits.holdout[0]:
        raise SystemExit(f"OSM snapshot {snapshot} is not before the hold-out ({exp.splits.holdout[0]}) (§5.2)")
    widths = {k: float(v) for k, v in bcfg["road_width_m"].items()}
    cells = pd.read_parquet(CELLS)
    proj = built.Projection(float(cells.centroid_lat.mean()), float(cells.centroid_lon.mean()))
    els = osm_elements(exp, snapshot, offline)

    feats = built.cell_features(
        built.cell_polygons(list(cells.cell_id), proj),
        built.area_shapes(els["buildings"], proj), built.line_shapes(els["roads"], proj),
        built.area_shapes(els["parking"], proj), built.line_shapes(els["drains"], proj, exclude_structures=False),
        widths,
    )
    feats["osm_snapshot"] = snapshot.isoformat()
    out = DATA / "processed" / f"built_{snapshot:%Y%m%d}_{exp.grid_version}.parquet"
    feats.to_parquet(out, index=False)
    d = feats.drop(columns=["cell_id", "osm_snapshot"]).describe().T[["min", "50%", "max"]].round(3)
    print(f"built ({snapshot}): {len(feats)} cells, {feats.n_buildings.sum():,} buildings -> {out}")
    print(d.to_string())
    return feats


def rainfall_dir(exp: ExperimentConfig, product: str) -> Path:
    return DATA / "interim" / "imerg" / exp.grid_version / product


def label_rain_products(exp: ExperimentConfig) -> List[str]:
    """Label rain products in order of preference: Final, then the fallback (D-025)."""
    ro = exp.raw["rainfall_obs"]
    return [p for p in (ro["label_product"], ro.get("label_fallback_product")) if p]


def step_rainfall(exp: ExperimentConfig, start: date, end: date, product: "str | None" = None,
                  include_holdout: bool = False, workers: int = 4) -> pd.DataFrame:
    """Observed IMERG rain for windows issued in [start, end] (D-014).

    Fetches from 4 days before start (72 h antecedent window + latency) to the day after end (the
    last 24 h window). Label products (Final) are label evidence: hold-out days need the unlock."""
    product = product or exp.feature_rain_product
    if product not in imerg.DATASETS:
        raise SystemExit(f"unknown product {product!r}; use one of {sorted(imerg.DATASETS)}")
    lo, hi = start - timedelta(days=4), end + timedelta(days=1)
    if product in label_rain_products(exp):
        h0, h1 = exp.splits.holdout
        if lo <= h1 and hi >= h0:
            splits.require_holdout_unlocked(exp.splits, include_holdout)

    cells = pd.read_parquet(CELLS)
    pixels = imerg.cell_pixels(cells)
    slab = imerg.slab_for(cells.centroid_lat, cells.centroid_lon)
    client = imerg.Client(imerg.credentials(ROOT.parent / ".env"))
    cache, man = DATA / "raw" / "imerg", DATA / "raw" / "manifest.jsonl"
    print(f"rainfall ({product}): {lo}..{hi}, {pixels.imerg_pixel.nunique()} IMERG pixels for {len(cells)} cells")

    out_dir = rainfall_dir(exp, product)
    out_dir.mkdir(parents=True, exist_ok=True)
    frames, unpublished = [], []
    for a, b in months(lo, hi):
        recs = []
        for d in imerg.days(a, b):
            try:
                recs.append(imerg.fetch_day(client, product, d, slab, cache, man, workers))
            except imerg.NotPublished:
                unpublished.append(d)          # e.g. Final runs months behind; retried next time
        if not recs:
            continue
        parts = [imerg.day_to_rows(r) for r in recs]
        px = pd.concat([p for p in parts if len(p)] or parts[:1], ignore_index=True)
        rows = imerg.to_cells(px, pixels)
        rows.to_parquet(out_dir / f"{a:%Y%m%d}_{b:%Y%m%d}.parquet", index=False)
        listed = sum(len(r["files"]) for r in recs)
        missing = sum(f["status"] != "ok" for r in recs for f in r["files"])
        expected = 48 * len(recs)
        # daily total per pixel, then the mean over pixels
        rain = px.groupby([px.obs_start.dt.floor("D"), "imerg_pixel"]).rain_mm.sum().groupby(level=0).mean()
        print(f"  {a}..{b}: {listed}/{expected} files listed, {missing} missing; "
              f"daily rain (pixel mean) median {rain.median():.1f} mm, max {rain.max():.1f} mm")
        frames.append(rows)
    if unpublished:
        print(f"  {len(unpublished)} days not listed by NASA yet ({unpublished[0]}..{unpublished[-1]}); "
              "they stay unobserved and are fetched on a later run")
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def load_rainfall(exp: ExperimentConfig, product: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    files = sorted(rainfall_dir(exp, product).glob("*.parquet"))
    if not files:
        raise SystemExit(f"no {product} rows; run the rainfall step first")
    rows = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    rows = rows[(rows.obs_start >= start) & (rows.obs_end <= end)]
    return rows.drop_duplicates(["cell_id", "product", "obs_start"])


REPORTS = ROOT.parent / "reports"


def step_audit(exp: ExperimentConfig, verify_checksums: bool = True) -> Path:
    from ground.ingest import audit

    a = audit.build(DATA, exp, verify_checksums=verify_checksums)
    out = REPORTS / "data_audit.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(audit.render(a, exp), encoding="utf8")
    print(f"audit: {len(a.flags)} flags -> {out}")
    for f in a.flags:
        print("  -", f)
    return out


def rainfall_ready(exp: ExperimentConfig, product: str, start: date, end: date, offline: bool) -> "str | None":
    """None if the rainfall step can run, else the reason it is skipped. Skipping is allowed (the
    audit flags it); a half-built rainfall file is not, so the step runs only if every day can be had."""
    lo, hi = start - timedelta(days=4), end + timedelta(days=1)
    wanted = list(imerg.days(lo, hi))
    cached = sum(imerg.cache_path(DATA / "raw" / "imerg", product, d).exists() for d in wanted)
    if cached == len(wanted):
        return None
    has_login = imerg.credentials(ROOT.parent / ".env") or (Path.home() / ".netrc").exists()
    if offline or not has_login:
        why = "offline" if offline else "no Earthdata login in ground/.env"
        return f"{why}; {cached}/{len(wanted)} days cached"
    return None


def step_rebuild(exp: ExperimentConfig, offline: bool = False, verify_checksums: bool = True) -> None:
    """Rebuild every processed file from stored inputs, in order, for train + development only.

    Downloads only what is not cached (nothing with --offline). The hold-out is never built here:
    that happens once, after the protocol is frozen (§9.1). Ends with the data audit."""
    start, end = exp.splits.train[0], exp.splits.development[1]
    t0 = time.time()
    done: List[str] = []

    def stage(name: str) -> None:
        print(f"\n== {name} ({time.time() - t0:.0f} s)")

    stage("grid")
    old = set(pd.read_parquet(CELLS).cell_id) if CELLS.exists() else None
    cells = step_grid(exp)
    if old is not None and old != set(cells.cell_id):
        print(f"  WARNING: the grid changed ({len(old)} -> {len(cells)} cells); every downstream file is rebuilt")
    done.append("grid")

    stage(f"weather {start}..{end}")
    step_weather(exp, start, end, offline=offline)
    done.append("weather")

    tcfg = exp.raw["terrain"]
    for product in [tcfg["dem_product"], *tcfg.get("sensitivity_products", [])]:
        stage(f"terrain {product}")
        step_terrain(exp, product, offline=offline)
        done.append(f"terrain-{product}")

    bcfg = exp.raw["built"]
    for snap in [bcfg["snapshot_date"], *bcfg.get("sensitivity_dates", [])]:
        stage(f"built (OSM {snap})")
        step_built(exp, date.fromisoformat(str(snap)), offline=offline)
        done.append(f"built-{snap}")

    for product in dict.fromkeys([exp.feature_rain_product, exp.raw["rainfall_obs"]["label_product"]]):
        stage(f"rainfall {product}")
        why = rainfall_ready(exp, product, start, end, offline)
        if why:
            print(f"  skipped: {why}")
            continue
        step_rainfall(exp, start, end, product)
        done.append(f"rainfall-{product}")

    stage(f"heatobs {start}..{end}")
    step_heatobs(exp, start, end, offline=offline)
    done.append("heatobs")

    stage(f"features {start}..{end}")
    step_features(exp, start, end)
    done.append("features")

    stage("model-ready table")
    step_table(exp, start, end)
    done.append("table")

    stage("evidence")
    sheets = sorted((DATA / "raw" / "evidence").glob("*.csv"))
    if sheets:
        from ground.ingest import evidence

        evidence.main([str(p) for p in sheets])
        done.append("evidence")
    else:
        print("  skipped: no sheets in data/raw/evidence/")

    stage("audit")
    step_audit(exp, verify_checksums)
    done.append("audit")
    print(f"\nrebuild finished in {time.time() - t0:.0f} s: {', '.join(done)}")


def load_weather(exp: ExperimentConfig, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    files = sorted(weather_dir(exp).glob("*.parquet"))
    if not files:
        raise SystemExit("no weather rows; run the weather step first")
    import pyarrow.parquet as pq

    # Text columns are dictionary-encoded (categoricals): ~26 M rows with heat would not fit as Python strings.
    cols = ["cell_id", "model", "variable", "valid_time", "lead_offset_days", "value", "available_at"]
    rows = pd.concat([pq.read_table(f, columns=cols, read_dictionary=["cell_id", "model", "variable"]).to_pandas()
                      for f in files], ignore_index=True)
    for c in ("cell_id", "model", "variable"):
        rows[c] = rows[c].astype("category")
    rows = rows[(rows.valid_time >= start) & (rows.valid_time < end)]
    # Overlapping downloads of the same value are identical; keep one. Sorted by time so each
    # window can be cut out with a binary search instead of a scan.
    rows = rows.drop_duplicates(["cell_id", "model", "variable", "valid_time", "lead_offset_days"])
    return rows.sort_values("valid_time", kind="stable").reset_index(drop=True)


def step_features(exp: ExperimentConfig, start: date, end: date, include_holdout: bool = False) -> pd.DataFrame:
    cells = pd.read_parquet(CELLS)
    issues = issue_times(start, end, exp.issue_hour_utc)
    rows = load_weather(exp, issues[0], issues[-1] + pd.Timedelta(hours=exp.window_hours))

    snaps = []
    times = rows.valid_time.dt.tz_convert(None).to_numpy()      # naive UTC, sorted
    for t in issues:
        naive = t.tz_convert(None)
        lo = times.searchsorted(naive.to_datetime64(), side="left")
        hi = times.searchsorted((naive + pd.Timedelta(hours=exp.window_hours)).to_datetime64(), side="left")
        sel = openmeteo.select_for_window(rows.iloc[lo:hi], t, exp.window_hours)
        f = window_features(sel, cells.cell_id, exp.window_hours, exp.forecast_models)
        f = f.merge(heat_window_features(sel, cells.cell_id, exp.window_hours, exp.forecast_models), on="cell_id")
        # The timing check covers every dynamic input, rain and heat alike.
        f["max_available_at"] = f[["max_available_at", "heat_max_available_at"]].max(axis=1)
        f = f.drop(columns="heat_max_available_at")
        f["issue_time"] = t
        snaps.append(f)
    df = pd.concat(snaps, ignore_index=True)
    df["window_start"] = df.issue_time
    df["window_end"] = df.issue_time + pd.Timedelta(hours=exp.window_hours)
    df["split"] = splits.assign(df, exp.splits)
    df["feature_version"] = FEATURE_VERSION

    if (df.split == "holdout").any():
        splits.require_holdout_unlocked(exp.splits, include_holdout)

    # Inputs must be known by issue time; a cell with no inputs at all has no timing to check.
    timed = df[df.max_available_at.notna()]
    problems = checks.available_at(timed)
    if problems:
        raise checks.LeakageError("; ".join(problems))

    out = DATA / "processed" / f"features_{FEATURE_VERSION}_{start:%Y%m%d}_{end:%Y%m%d}.parquet"
    df.to_parquet(out, index=False)
    summarise(df, out)
    return df


def step_table(exp: ExperimentConfig, start: date, end: date) -> pd.DataFrame:
    """Model-ready table (§7): forecast features + antecedent rain + terrain + built environment,
    one row per cell-window, columns in feature_spec order. Writes configs/feature_spec.json too."""
    from ground.features import table
    from ground.ingest import rainfall_obs

    fpath = DATA / "processed" / f"features_{FEATURE_VERSION}_{start:%Y%m%d}_{end:%Y%m%d}.parquet"
    if not fpath.exists():
        raise SystemExit(f"no {fpath.name}; run the features step for {start}..{end} first")
    feats = pd.read_parquet(fpath)
    cells = pd.read_parquet(CELLS)
    dem_product = exp.raw["terrain"]["dem_product"]
    snapshot = date.fromisoformat(str(exp.raw["built"]["snapshot_date"]))
    if snapshot >= exp.splits.holdout[0]:
        raise SystemExit(f"OSM snapshot {snapshot} is not before the hold-out (§5.2)")
    terrain = pd.read_parquet(DATA / "processed" / f"terrain_{dem_product}_{exp.grid_version}.parquet")
    built = pd.read_parquet(DATA / "processed" / f"built_{snapshot:%Y%m%d}_{exp.grid_version}.parquet")

    product = exp.feature_rain_product
    ante, ante_product = None, None
    if sorted(rainfall_dir(exp, product).glob("*.parquet")):
        issues = sorted(feats.issue_time.unique())
        obs = load_rainfall(exp, product, pd.Timestamp(issues[0]) - pd.Timedelta(days=4), pd.Timestamp(issues[-1]))
        parts = []
        for t in issues:
            a = rainfall_obs.antecedent_features(obs, pd.Timestamp(t), product, exp.antecedent_hours)
            a["issue_time"] = t
            parts.append(a)
        ante, ante_product = pd.concat(parts, ignore_index=True), product
    else:
        print(f"table: no {product} rows yet, so ante_rain_* are NaN and miss_ante_hours = 72 (D-014)")

    df = table.build(feats, cells, terrain, built, ante, ante_product)
    timed = df[df.max_available_at.notna()]
    problems = checks.available_at(timed) + checks.split_separation(df[df.split.notna()], exp.splits)
    if problems:
        raise checks.LeakageError("; ".join(problems))

    out = DATA / "processed" / f"model_table_{FEATURE_VERSION}_{start:%Y%m%d}_{end:%Y%m%d}.parquet"
    df.to_parquet(out, index=False)
    table.write_spec(CONFIGS / "feature_spec.json", FEATURE_VERSION)
    print(f"table: {len(df):,} cell-windows x {len(table.FEATURES)} features -> {out}")
    print(f"  splits: {df.split.value_counts(dropna=False).to_dict()}; spec -> configs/feature_spec.json")
    sm = table.summary(df)
    print(sm[sm.missing > 0][["feature", "missing"]].to_string(index=False))
    return df


def protocol_config(exp: ExperimentConfig):
    from ground.labels.protocol import ProtocolConfig

    return ProtocolConfig(version=exp.protocol_version, qualifying_severity=exp.qualifying_severity,
                          dry_window_mm=exp.dry_window_mm, sar_could_flood_mm=exp.sar_could_flood_mm)


def sar_path(exp: ExperimentConfig) -> Path:
    return DATA / "processed" / f"sar_cells_{exp.grid_version}.parquet"


def step_sar(exp: ExperimentConfig, start: date, end: date, include_holdout: bool = False) -> pd.DataFrame:
    """Sentinel-1 passes -> per-cell new-water flags for the SAR negative basis (D-026). Labels only."""
    import requests
    from affine import Affine

    from ground.ingest import sentinel1
    from ground.spatial import pixels

    scfg = exp.raw["sar"]
    if end >= exp.splits.holdout[0]:
        splits.require_holdout_unlocked(exp.splits, include_holdout)      # SAR is label evidence
    cells = pd.read_parquet(CELLS)
    m = float(scfg["grid_m"])
    minx, miny, maxx, maxy = pixels.utm_bounds(cells.centroid_lon, cells.centroid_lat)
    width, height = int(np.ceil((maxx - minx) / m)), int(np.ceil((maxy - miny) / m))
    transform = Affine(m, 0, minx, 0, -m, maxy)
    gdesc = {"crs": pixels.UTM31N, "grid_m": m, "origin": [round(minx, 1), round(maxy, 1)], "shape": [height, width]}
    root = DATA / "interim" / "sentinel1" / exp.grid_version
    root.mkdir(parents=True, exist_ok=True)
    pc_path = root / f"pixel_cells_{int(m)}m.npy"
    if pc_path.exists():
        pix_cells = np.load(pc_path, allow_pickle=True)
    else:
        pix_cells = pixels.pixel_cells(transform, width, height, pixels.UTM31N, exp.h3_resolution, cells.cell_id)
        np.save(pc_path, pix_cells)

    bbox = (float(cells.centroid_lon.min()) - 0.01, float(cells.centroid_lat.min()) - 0.01,
            float(cells.centroid_lon.max()) + 0.01, float(cells.centroid_lat.max()) + 0.01)
    passes = sentinel1.search(bbox, f"{start}", f"{end}", requests.post)
    print(f"sar: {len(passes)} Sentinel-1 RTC passes {start}..{end}, grid {height}x{width} at {m:.0f} m", flush=True)
    cache = sentinel1.Cache(root / "masks", DATA / "raw" / "manifest.jsonl")
    tok, failed = None, []
    for i, p in enumerate(passes, 1):
        if cache.path(p.item_id).exists():
            continue
        tok = tok or sentinel1.token(requests.get)
        db = None
        for attempt in range(3):
            try:
                db = sentinel1.read_vv_db(f"{p.vv_href}?{tok}", pixels.UTM31N, transform, width, height)
                break
            except Exception as e:                   # expired token: refresh and retry; else skip the pass
                if "403" in str(e) and attempt < 2:
                    time.sleep(5 * (attempt + 1))
                    tok = sentinel1.token(requests.get)
                    continue
                print(f"  {p.item_id}: failed ({type(e).__name__}: {str(e)[:120]})", flush=True)
                break
        if db is None:
            failed.append(p.item_id)
            continue
        cache.save(p, sentinel1.water_mask(db, float(scfg["vv_water_db"])), gdesc)
        if i % 10 == 0:
            print(f"  {i}/{len(passes)} passes", flush=True)

    masks = {p.item_id: cache.load(p.item_id) for p in passes}
    masks = {k: v for k, v in masks.items() if v is not None}
    t0, t1 = (pd.Timestamp(d, tz="UTC") for d in exp.splits.train)
    train_ids = [p.item_id for p in passes if t0 <= p.time < t1 + pd.Timedelta(days=1) and p.item_id in masks]
    if len(train_ids) < int(scfg["min_obs"]):
        raise SystemExit(f"only {len(train_ids)} training-period passes; the permanent-water mask needs "
                         f"at least {scfg['min_obs']}")
    perm = sentinel1.permanent_water([masks[k] for k in train_ids], float(scfg["permanent_share"]),
                                     int(scfg["min_obs"]))
    snap = date.fromisoformat(str(scfg["built_snapshot"]))
    built = pd.read_parquet(DATA / "processed" / f"built_{snap:%Y%m%d}_{exp.grid_version}.parquet")
    imp = built.set_index("cell_id").built_impervious_frac
    rows = []
    for p in passes:
        if p.item_id not in masks:
            continue
        st = sentinel1.cell_stats(masks[p.item_id], perm, pix_cells)
        st["usable"] = sentinel1.usable(st, imp, int(scfg["min_land_px"]), float(scfg["max_impervious_frac"]))
        st["new_water"] = sentinel1.new_water(st, float(scfg["new_water_frac"]), int(scfg["min_new_px"]))
        st.insert(0, "pass_time", p.time)
        st.insert(0, "item_id", p.item_id)
        st["orbit_state"] = p.orbit_state
        rows.append(st)
    out = pd.concat(rows, ignore_index=True)
    out["split"] = splits.assign(out.assign(window_start=out.pass_time, window_end=out.pass_time), exp.splits)
    prev = pd.read_parquet(sar_path(exp)) if sar_path(exp).exists() else None
    if prev is not None:
        out = pd.concat([prev[~prev.item_id.isin(out.item_id)], out], ignore_index=True)
    out.to_parquet(sar_path(exp), index=False)
    u = out[out.usable]
    print(f"sar: {out.item_id.nunique()} passes, {len(train_ids)} in training for the permanent-water mask "
          f"({perm.mean():.0%} of pixels permanent/unseen); usable in {u.cell_id.nunique()} of {len(cells)} cells; "
          f"usable cell-passes {len(u):,}, with new water {int(u.new_water.sum()):,}; failed {len(failed)} -> "
          f"{sar_path(exp).name}")
    return out


def sar_passes_by_cell(exp: ExperimentConfig) -> Dict[str, list]:
    """Usable passes per cell for the protocol (D-026); empty when the sar step hasn't run."""
    from ground.labels.protocol import SarPass

    if "sar" not in exp.raw or not exp.raw["sar"].get("use_for_labels", False) or not sar_path(exp).exists():
        return {}                                  # D-026: off until a detector passes the rain check
    s = pd.read_parquet(sar_path(exp))
    s = s[s.usable & (s.split != "holdout")]
    out: Dict[str, list] = {}
    for r in s.itertuples():
        out.setdefault(r.cell_id, []).append(SarPass(pd.Timestamp(r.pass_time), bool(r.new_water)))
    return out


def embeddings_path(exp: ExperimentConfig) -> Path:
    return DATA / "processed" / f"embeddings_aef_{exp.grid_version}.parquet"


def step_embeddings(exp: ExperimentConfig, years: "Sequence[int] | None" = None) -> pd.DataFrame:
    """AlphaEarth annual embeddings, one 64-d unit vector per cell and year (D-027, handbook C4)."""
    import requests

    from ground.ingest import aef, manifest
    from ground.spatial import pixels

    ecfg = exp.raw["embeddings"]
    years = [int(y) for y in (years or ecfg["years"])]
    idx_path = DATA / "raw" / "aef" / "aef_index.parquet"
    if not idx_path.exists():
        idx_path.parent.mkdir(parents=True, exist_ok=True)
        r = requests.get(aef.INDEX_URL, timeout=300)
        r.raise_for_status()
        idx_path.write_bytes(r.content)
        manifest.append(DATA / "raw" / "manifest.jsonl", manifest.ManifestRecord(
            "source-cooperative", aef.INDEX_URL, datetime.now(timezone.utc).isoformat(timespec="seconds"),
            aef.LICENCE, manifest.sha256_file(idx_path), "aef-v1", str(idx_path)))
    import pyarrow.parquet as pq

    tbl = pq.read_table(idx_path)
    index = tbl.drop([c for c in ("geom", "geom_bbox", "geometry") if c in tbl.schema.names]).to_pandas()
    cells = pd.read_parquet(CELLS)
    lonlat = (float(cells.centroid_lon.min()) - 0.01, float(cells.centroid_lat.min()) - 0.01,
              float(cells.centroid_lon.max()) + 0.01, float(cells.centroid_lat.max()) + 0.01)
    tiles = aef.tiles(index, lonlat, years)
    ub = pixels.utm_bounds(cells.centroid_lon, cells.centroid_lat)
    frames, pix_cache = [], {}
    for t in tiles.itertuples():
        if t.crs != pixels.UTM31N:
            raise SystemExit(f"{t.year}: tile is in {t.crs}, expected {pixels.UTM31N}")
        href = aef.https(t.path)
        raw, tr = aef.read_window(href, ub)
        key = (tuple(tr), raw.shape[1:])
        if key not in pix_cache:
            pix_cache[key] = pixels.pixel_cells(tr, raw.shape[2], raw.shape[1], pixels.UTM31N,
                                                exp.h3_resolution, cells.cell_id)
        cm = aef.cell_means(raw, pix_cache[key])
        cm.insert(1, "year", int(t.year))
        frames.append(cm)
        print(f"embeddings {t.year}: window {raw.shape[1]}x{raw.shape[2]} px, {len(cm)} cells, "
              f"median {int(cm.n_pixels.median())} px per cell", flush=True)
        manifest.append(DATA / "raw" / "manifest.jsonl", manifest.ManifestRecord(
            "source-cooperative", json_dumps({"tile": href, "utm_bounds": [round(v, 1) for v in ub]}),
            datetime.now(timezone.utc).isoformat(timespec="seconds"), aef.LICENCE,
            manifest.sha256_bytes(raw.tobytes()), "aef-v1-cell-means", str(embeddings_path(exp))))
    out = pd.concat(frames, ignore_index=True)
    out.to_parquet(embeddings_path(exp), index=False)
    piv = out.set_index(["year", "cell_id"])[aef.COLUMNS]
    for a, b in zip(years, years[1:]):
        if a in piv.index.levels[0] and b in piv.index.levels[0]:
            cos = (piv.loc[a] * piv.loc[b].reindex(piv.loc[a].index)).sum(axis=1)
            print(f"  {a} vs {b}: median cosine similarity per cell {cos.median():.3f} (min {cos.min():.3f})")
    print(f"embeddings: {len(out)} rows -> {embeddings_path(exp).name}")
    return out


def json_dumps(obj: object) -> str:
    import json

    return json.dumps(obj, sort_keys=True)


def load_labels_covering(exp: ExperimentConfig, start: date, end: date) -> pd.DataFrame:
    """Labels for windows issued in [start, end], from the exact file or any labels file covering it."""
    p = labels_path(exp, start, end)
    if not p.exists():
        for f in sorted((DATA / "processed").glob(f"labels_flood_{exp.protocol_version}_*_*.parquet")):
            a, b = (datetime.strptime(x, "%Y%m%d").date() for x in f.stem.split("_")[-2:])
            if a <= start and b >= end:
                p = f
                break
        else:
            raise SystemExit(f"no labels covering {start}..{end}; run the labels step first")
    lab = pd.read_parquet(p)
    ws = pd.to_datetime(lab.window_start, utc=True)
    lo, hi = pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=1)
    return lab[(ws >= lo) & (ws < hi)]


def labels_path(exp: ExperimentConfig, start: date, end: date) -> Path:
    return DATA / "processed" / f"labels_flood_{exp.protocol_version}_{start:%Y%m%d}_{end:%Y%m%d}.parquet"


def label_window_rain(exp: ExperimentConfig, ws: Sequence) -> "pd.DataFrame | None":
    """Observed window rain for labels: IMERG Final first, then the fallback product (D-025)."""
    from ground.ingest import rainfall_obs

    by_product = []
    for product in label_rain_products(exp):
        if not sorted(rainfall_dir(exp, product).glob("*.parquet")):
            continue
        obs = load_rainfall(exp, product, pd.Timestamp(ws[0]), pd.Timestamp(ws[-1]) + pd.Timedelta(days=1))
        parts = []
        for w in ws:
            w = pd.Timestamp(w)
            r = rainfall_obs.window_rain_for_labels(obs, w, w + pd.Timedelta(hours=exp.window_hours), product)
            parts.append(pd.DataFrame({"cell_id": r.index, "window_start": w, "rain_mm": r.to_numpy()}))
        by_product.append((product, pd.concat(parts, ignore_index=True)))
    return rainfall_obs.combine_label_rain(by_product) if by_product else None


def step_labels(exp: ExperimentConfig, start: date, end: date) -> pd.DataFrame:
    """Protocol v1 flood labels for every cell-window (§6). Without evidence there are no
    positives; without IMERG Final there are no dry-window negatives; the rest stays unknown."""
    from ground.ingest import rainfall_obs
    from ground.labels import review

    fpath = DATA / "processed" / f"features_{FEATURE_VERSION}_{start:%Y%m%d}_{end:%Y%m%d}.parquet"
    if not fpath.exists():
        raise SystemExit(f"no {fpath.name}; run the features step first")
    windows = pd.read_parquet(fpath, columns=["cell_id", "window_start", "window_end", "split"])
    windows = windows[windows.split != "holdout"]        # hold-out labels wait for the frozen protocol
    ev_path = DATA / "interim" / "evidence.parquet"
    ev = pd.read_parquet(ev_path) if ev_path.exists() else None
    evidence = review.evidence_objects(ev) if ev is not None else []

    window_rain = label_window_rain(exp, sorted(windows.window_start.unique()))
    sar = sar_passes_by_cell(exp)

    labels = review.protocol_labels(windows, evidence, protocol_config(exp), window_rain, sar)
    if exp.raw["labels"].get("weak", {}).get("enabled"):
        labels = weak_flood_labels(exp, labels, start, end)
    out = labels_path(exp, start, end)
    labels.to_parquet(out, index=False)
    used = labels.rain_product.value_counts().to_dict() if window_rain is not None else {}
    print(f"labels: {len(labels):,} cell-windows, {len(evidence)} evidence items, "
          f"label rain by product {used or 'none (no dry-window negatives)'}, "
          f"SAR passes usable in {len(sar)} cells -> {out.name}")
    counts = review.label_counts(labels, "split", exp.raw["evaluation"].get("rainy_window_mm"))
    print(counts.to_string(index=False))
    return labels


def hazard_splits(exp: ExperimentConfig, hazard: str):
    """Heat has its own train/development (D-028): the shared development season has no hot months."""
    return exp.heat_splits if hazard == "heat" and exp.heat_splits is not None else exp.splits


def heat_labels_path(exp: ExperimentConfig, start: date, end: date) -> Path:
    return DATA / "processed" / f"labels_heat_{exp.protocol_version}_{start:%Y%m%d}_{end:%Y%m%d}.parquet"


def step_heat_labels(exp: ExperimentConfig, start: date, end: date) -> pd.DataFrame:
    """Heat labels for train and development from observed ERA5-Land wet-bulb (D-016, D-028).
    The danger level comes from the training season only; the hold-out is never labelled here."""
    from ground.features.heat import window_wetbulb_for_labels
    from ground.labels import heat as heat_lab

    tpath = DATA / "processed" / f"model_table_{FEATURE_VERSION}_{start:%Y%m%d}_{end:%Y%m%d}.parquet"
    if not tpath.exists():
        raise SystemExit(f"no {tpath.name}; run the table step first")
    windows = pd.read_parquet(tpath, columns=["cell_id", "window_start", "window_end", "split"])
    windows = windows.assign(split=splits.assign(windows, hazard_splits(exp, "heat")))
    windows = windows[windows.split.isin(["train", "development"])]
    files = sorted(heatobs_dir(exp).glob("*.parquet"))
    if not files:
        raise SystemExit("no observed heat: run heatobs for the same dates first")
    obs = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    obs = obs.drop_duplicates(["cell_id", "valid_time"]).sort_values("valid_time")
    parts = []
    for (ws, we), g in windows.groupby(["window_start", "window_end"]):
        o = obs[(obs.valid_time >= ws) & (obs.valid_time < we)]
        r = window_wetbulb_for_labels(o, ws, we) if len(o) else pd.DataFrame(columns=["obs_twb_max", "obs_tmax"])
        parts.append(g.drop(columns="window_end").merge(r, left_on="cell_id", right_index=True, how="left"))
    w = pd.concat(parts, ignore_index=True)
    hcfg = exp.raw["heat"]
    level = heat_lab.danger_level(w.loc[w.split == "train", "obs_twb_max"],
                                  hcfg.get("danger_wetbulb_c"), hcfg.get("danger_wetbulb_percentile"))
    labels = heat_lab.heat_labels(w, level)
    out = heat_labels_path(exp, start, end)
    labels.to_parquet(out, index=False)
    rule = ("fixed" if hcfg.get("danger_wetbulb_c") is not None
            else f"training {hcfg.get('danger_wetbulb_percentile'):g}th percentile")
    print(f"heat labels: danger wet-bulb {level:.2f} °C ({rule}) -> {out.name}")
    for split, g in labels.groupby("split"):
        print(f"  {split}: {int((g.label == 1).sum()):,} positive, {int((g.label == 0).sum()):,} negative, "
              f"{int(g.label.isna().sum()):,} unknown")
    return labels


def weak_flood_labels(exp: ExperimentConfig, labels: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    """Label model over the labelling functions (D-029); the protocol label is kept as protocol_label."""
    from ground.ingest.audit import md_table
    from ground.labels import weak

    tpath = DATA / "processed" / f"model_table_{FEATURE_VERSION}_{start:%Y%m%d}_{end:%Y%m%d}.parquet"
    if not tpath.exists():
        raise SystemExit(f"weak labels need static cell features: no {tpath.name}; run the table step first")
    static = (pd.read_parquet(tpath, columns=["cell_id", "phy_low_hand_frac", "built_impervious_frac", "phy_hand_median"])
              .drop_duplicates("cell_id"))
    df = labels.rename(columns={"label": "protocol_label"}).merge(static, on="cell_id", how="left", validate="many_to_one")
    cfg = weak.config_from(exp.raw)
    out, summary = weak.apply(df, cfg, df.split == "train")
    out = out.drop(columns=["phy_low_hand_frac", "built_impervious_frac", "phy_hand_median"])
    out["label"] = out.label.astype("Float64")
    rep = REPORTS / "weak_labels.md"
    counts = (out.groupby("split").label.agg(positive=lambda x: int((x == 1).sum()), negative=lambda x: int((x == 0).sum()),
                                              unknown=lambda x: int(x.isna().sum())).reset_index())
    rep.write_text("\n".join([
        "# Weak flood labels (D-029)", "",
        "Labelling functions vote on each cell-window from observed rain, terrain and paving; a data-programming "
        "label model (Snorkel-style, fixed class balance) fitted on the training season weighs them. **These are not verified floods**: "
        "they are rain and ground conditions the rules associate with flooding. Evidence, where it exists, overrides them.", "",
        f"Class prior used: {summary.attrs['prior']:.3f}. Training cut-offs: low-HAND share >= "
        f"{summary.attrs['cut_low_hand_frac']:.3f}, impervious share >= {summary.attrs['cut_impervious']:.3f}, "
        f"median HAND >= {summary.attrs['cut_hand_median']:.2f} m.", "",
        md_table(summary.round(3)), "", "Labels per split:", "", md_table(counts)]) + "\n", encoding="utf8")
    print(f"weak labels (D-029): prior {summary.attrs['prior']:.3f} -> {rep.name}")
    print(summary.round(3).to_string(index=False))
    return out


def review_dir(batch: str) -> Path:
    return DATA / "review" / batch


def step_review_sample(exp: ExperimentConfig, start: date, end: date, n: int, reviewers: List[str],
                       seed: int = 0, strategy: str = "stratified") -> Path:
    """Write one blind sheet per reviewer (§6.5). The protocol labels stay in sample.parquet,
    which reviewers don't open."""
    import json

    from ground.labels import review

    if len(reviewers) != 2 or len(set(reviewers)) != 2:
        raise SystemExit("give two different reviewer codes, e.g. --reviewers OC AD (a third adjudicates later)")
    labels = pd.read_parquet(labels_path(exp, start, end))
    cells = pd.read_parquet(CELLS)
    ev_path = DATA / "interim" / "evidence.parquet"
    ev = pd.read_parquet(ev_path) if ev_path.exists() else pd.DataFrame(columns=["cell_id"])
    if strategy == "uncertainty":
        model_p = None
        art = ROOT.parent / "artifacts" / f"stack_flood_all_{FEATURE_VERSION}.joblib"
        if art.exists():
            import joblib
            frame = model_frame(exp, start, end, "flood")
            model_p = pd.Series(joblib.load(art).predict_proba(frame),
                                index=pd.MultiIndex.from_frame(frame[["cell_id", "window_start"]]))
        sample = review.active_learning_sample(labels, cells, n, seed, model_p)
        print(f"active learning: {len(sample)} items by uncertainty"
              + (" and model disagreement" if model_p is not None else " (no trained stack: label model only)"))
    else:
        sample = review.sample_for_review(labels, cells, n, seed)
    batch = f"{datetime.now(timezone.utc):%Y%m%d}_{'al' if strategy == 'uncertainty' else 'n'}{len(sample)}"
    d = review_dir(batch)
    d.mkdir(parents=True, exist_ok=True)
    sample.to_parquet(d / "sample.parquet", index=False)
    for k, code in enumerate(reviewers):
        review.reviewer_sheet(sample, ev, seed=seed + 1 + k).to_csv(d / f"{code}.csv", index=False)
    (d / "batch.json").write_text(json.dumps({"reviewers": reviewers, "seed": seed, "n": len(sample),
                                              "protocol_version": exp.protocol_version}, indent=2))
    st = sample.assign(state=sample.label.astype("string").fillna("unknown"))
    print(f"review batch {batch}: {len(sample)} items, by protocol state {st.state.value_counts().to_dict()}, "
          f"{sample.cv_block.nunique()} CV blocks, splits {sample.split.value_counts().to_dict()}")
    print(f"  sheets: {', '.join(str(d / (c + '.csv')) for c in reviewers)}")
    return d


def step_review_check(exp: ExperimentConfig, batch: str) -> None:
    """Check returned sheets, report agreement, write the adjudication sheet, and when it is
    filled in, the reviewed set."""
    import json

    from ground.labels import review

    d = review_dir(batch)
    meta = json.loads((d / "batch.json").read_text())
    sample = pd.read_parquet(d / "sample.parquet")
    revs, problems = [], []
    for code in meta["reviewers"]:
        r, p = review.read_reviews(pd.read_csv(d / f"{code}.csv", dtype=str), f"{code}.csv")
        revs.append(r)
        problems += p
    for p in problems:
        print("FIX:", p)
    stats, dis = review.agreement(*revs)
    (d / "agreement.json").write_text(json.dumps(stats, indent=2))
    print("agreement:", {k: (round(v, 3) if isinstance(v, float) else v) for k, v in stats.items()})
    adj_path = d / "adjudication.csv"
    adjudicated = None
    if adj_path.exists():
        adj, p = review.read_reviews(pd.read_csv(adj_path, dtype=str), "adjudication.csv")
        for x in p:
            print("FIX:", x)
        adjudicated = adj
    elif len(dis):
        dis.to_csv(adj_path, index=False)
        print(f"  {len(dis)} disagreements -> {adj_path} (for the third reviewer)")
    rs = review.reviewed_set(sample, *revs, adjudicated)
    out = DATA / "processed" / f"reviewed_set_{batch}.parquet"
    rs.to_parquet(out, index=False)
    print(f"  reviewed set: {len(rs)} items, resolution {rs.resolution.value_counts().to_dict()}, "
          f"labels {rs.reviewed_label.value_counts(dropna=False).to_dict()} -> {out.name}")


def model_frame(exp: ExperimentConfig, start: date, end: date, hazard: str) -> pd.DataFrame:
    """Model table + labels for train and development (the hold-out never enters model building)."""
    tpath = DATA / "processed" / f"model_table_{FEATURE_VERSION}_{start:%Y%m%d}_{end:%Y%m%d}.parquet"
    if not tpath.exists():
        raise SystemExit(f"no {tpath.name}; run the table step first")
    df = pd.read_parquet(tpath)
    if hazard == "flood":
        lpath = labels_path(exp, start, end)
        if not lpath.exists():
            raise SystemExit(f"no {lpath.name}; run the labels step first")
        lab = pd.read_parquet(lpath, columns=["cell_id", "window_start", "label", "observed_rain_mm"])
        df = df.merge(lab, on=["cell_id", "window_start"], how="left", validate="one_to_one")
    else:
        lpath = heat_labels_path(exp, start, end)
        if not lpath.exists():
            raise SystemExit(f"no {lpath.name}; run labels --hazard heat first")
        lab = pd.read_parquet(lpath, columns=["cell_id", "window_start", "label", "obs_twb_max"])
        df = df.merge(lab, on=["cell_id", "window_start"], how="left", validate="one_to_one")
        df["split"] = splits.assign(df, hazard_splits(exp, hazard))
    df = with_embeddings(exp, df, hazard)
    return df[df.split.isin(["train", "development"])]


def with_embeddings(exp: ExperimentConfig, df: pd.DataFrame, hazard: str = "flood") -> pd.DataFrame:
    """Attach emb_pc1..k (D-027): the Y-2 AlphaEarth layer, components fitted on the layers that
    training-season rows use. Only the emb feature sets read these columns."""
    from ground.ingest import aef

    path = embeddings_path(exp)
    if not path.exists() or "issue_time" not in df.columns:
        return df
    ecfg = exp.raw["embeddings"]
    pub = aef.published_dates(ecfg["published"])
    lag, req = int(ecfg.get("lag_years", 2)), bool(ecfg.get("require_published", True))
    tr = hazard_splits(exp, hazard).train
    fit_years = sorted({aef.layer_for(pd.Timestamp(y, 7, 1, tz="UTC"), pub, lag, req)
                        for y in range(tr[0].year, tr[1].year + 1)} - {None})
    return aef.attach(df, pd.read_parquet(path), pub, lag, req, int(ecfg.get("n_components", 5)), fit_years)


def step_logreg(exp: ExperimentConfig, start: date, end: date, hazard: str = "flood",
                feature_sets: Sequence[str] = ("weather", "all")) -> pd.DataFrame:
    """Stage B logistic regression (§8), one model per feature set (weather vs all = RQ3)."""
    import json

    import joblib

    from ground.evaluation import metrics
    from ground.ingest.audit import md_table
    from ground.models import logreg

    df = model_frame(exp, start, end, hazard)
    train, dev = df[df.split == "train"], df[df.split == "development"]
    print(f"logreg ({hazard}) train {metrics.counts(train.label)}; development {metrics.counts(dev.label)}")
    if train.label.notna().sum() == 0:
        raise SystemExit(f"{hazard} logistic regression: no known labels in train. Collect evidence first (Milestone 0-2).")
    problems = checks.fit_cutoff(train[train.label.notna()], hazard_splits(exp, hazard), f"{hazard} logistic regression")
    if problems:
        raise checks.LeakageError("; ".join(problems))
    rainy = exp.raw["evaluation"].get("rainy_window_mm")
    reports, art_dir = [], ROOT.parent / "artifacts"
    art_dir.mkdir(parents=True, exist_ok=True)
    for fs in feature_sets:
        try:
            m = logreg.fit(train, hazard, fs)
        except ValueError as e:
            raise SystemExit(f"logreg ({hazard}): {e}. Collect evidence first (Milestone 0-2).")
        m.threshold = logreg.choose_threshold(m, dev)
        rep = logreg.evaluate(m, dev, rainy).assign(feature_set=fs)
        reports.append(rep)
        stem = f"logreg_{hazard}_{fs}_{FEATURE_VERSION}"
        joblib.dump(m, art_dir / f"{stem}.joblib")
        (art_dir / f"{stem}.json").write_text(json.dumps({
            "hazard": hazard, "feature_set": fs, "features": m.features, "dropped": m.dropped, "C": m.C,
            "cv_pr_auc": {str(k): v for k, v in m.cv_scores.items()}, "threshold": m.threshold,
            "feature_version": FEATURE_VERSION, "protocol_version": exp.protocol_version, "notes": m.notes}, indent=2))
        out = REPORTS / f"logreg_{hazard}_{fs}.md"
        coefs = m.coefficients()
        out.write_text("\n".join([
            f"# Logistic regression: {hazard}, {fs} features", "",
            f"Fitted on the training season ({int(train.label.notna().sum())} known windows); C = {m.C:g} by spatial "
            f"block cross-validation; threshold {m.threshold:.3f} chosen on the development season. "
            "Scores are on the development season, so they are optimistic for the threshold; the hold-out is untouched.",
            "", md_table(rep.drop(columns="feature_set")),
            "Dropped features: " + (", ".join(f"`{k}` ({v})" for k, v in m.dropped.items()) or "none"), "",
            "Standardised coefficients (a sign against `feature_spec.json` is flagged, not forced):", "",
            md_table(coefs)]) + "\n", encoding="utf8")
        print(f"  {fs}: C={m.C:g}, threshold {m.threshold:.3f}, dropped {list(m.dropped)} -> {out.name}")
    allrep = pd.concat(reports, ignore_index=True)
    print(allrep.to_string(index=False))
    return allrep


def step_lgbm(exp: ExperimentConfig, start: date, end: date, hazard: str = "flood",
              feature_sets: Sequence[str] = ("weather", "all")) -> pd.DataFrame:
    """Stage B monotonic LightGBM (§8), one model per feature set (weather vs all = RQ3)."""
    import json

    import joblib

    from ground.evaluation import metrics
    from ground.ingest.audit import md_table
    from ground.models import lgbm

    df = model_frame(exp, start, end, hazard)
    train, dev = df[df.split == "train"], df[df.split == "development"]
    print(f"lgbm ({hazard}) train {metrics.counts(train.label)}; development {metrics.counts(dev.label)}")
    if train.label.notna().sum() == 0:
        raise SystemExit(f"{hazard} LightGBM: no known labels in train. Collect evidence first (Milestone 0-2).")
    problems = checks.fit_cutoff(train[train.label.notna()], hazard_splits(exp, hazard), f"{hazard} LightGBM")
    if problems:
        raise checks.LeakageError("; ".join(problems))
    rainy = exp.raw["evaluation"].get("rainy_window_mm")
    reports, art_dir = [], ROOT.parent / "artifacts"
    art_dir.mkdir(parents=True, exist_ok=True)
    for fs in feature_sets:
        try:
            m = lgbm.fit(train, hazard, fs)
        except ValueError as e:
            raise SystemExit(f"lgbm ({hazard}): {e}. Collect evidence first (Milestone 0-2).")
        m.threshold = lgbm.choose_threshold(m, dev)
        viol = lgbm.monotone_violations(m, dev if len(dev) else train)
        if any(viol.values()):
            raise SystemExit(f"lgbm ({hazard}, {fs}): monotone constraint broken: {viol}")
        rep = lgbm.evaluate(m, dev, rainy).assign(feature_set=fs)
        reports.append(rep)
        stem = f"lgbm_{hazard}_{fs}_{FEATURE_VERSION}"
        joblib.dump(m, art_dir / f"{stem}.joblib")
        m.model.booster_.save_model(str(art_dir / f"{stem}.txt"))
        (art_dir / f"{stem}.json").write_text(json.dumps({
            "hazard": hazard, "feature_set": fs, "features": m.features, "monotone": m.monotone,
            "dropped": m.dropped, "params": m.params, "cv_pr_auc": m.cv_scores, "threshold": m.threshold,
            "feature_version": FEATURE_VERSION, "protocol_version": exp.protocol_version, "notes": m.notes}, indent=2))
        out = REPORTS / f"lgbm_{hazard}_{fs}.md"
        out.write_text("\n".join([
            f"# Monotonic LightGBM: {hazard}, {fs} features", "",
            f"Fitted on the training season ({int(train.label.notna().sum())} known windows) with "
            f"{sum(1 for v in m.monotone if v)} monotonic constraints from `feature_spec.json`; settings "
            f"{m.params} by spatial block cross-validation; threshold {m.threshold:.3f} chosen on the "
            "development season. Scores are on the development season; the hold-out is untouched.",
            "", md_table(rep.drop(columns="feature_set")),
            "Constraint check (rows where nudging a constrained feature moved the prediction the wrong way): "
            + ", ".join(f"`{k}` {v}" for k, v in viol.items()), "",
            "Dropped features: " + (", ".join(f"`{k}` ({v})" for k, v in m.dropped.items()) or "none"), "",
            "Feature importance (gain):", "", md_table(m.importance())]) + "\n", encoding="utf8")
        print(f"  {fs}: {m.params}, threshold {m.threshold:.3f}, constraint violations {sum(viol.values())} -> {out.name}")
    allrep = pd.concat(reports, ignore_index=True)
    print(allrep.to_string(index=False))
    return allrep


PANEL_DIR = REPORTS / "advisor_panel"


def step_advisor_panel(url: str, raters: Sequence[str]) -> Path:
    """Expert-panel kit (D-040): ask the running advisor the 30 panel questions and write one blind
    rating sheet per expert to reports/advisor_panel/."""
    import requests

    from ground.advisor import panel

    if len(raters) < 2:
        raise SystemExit("give at least two expert codes, e.g. --reviewers E1 E2 E3")
    test = pd.read_csv(CONFIGS / "advisor" / "questions_test.csv")
    pick = panel.choose(test)
    rows = []
    for k, r in enumerate(pick.itertuples()):
        resp = requests.post(url.rstrip("/") + "/public/advisor", json={"question": r.question, "language": r.lang},
                             timeout=60, headers={"User-Agent": "ground-panel"})
        resp.raise_for_status()
        a = resp.json()
        rows.append({"item": f"Q{k + 1:02d}", "language": r.lang, "question": r.question, "answer": a.get("answer", ""),
                     "intent_expected": r.intent, "intent_matched": a.get("intent"), "engine": a.get("engine"),
                     "answer_language": a.get("language")})
    ans = pd.DataFrame(rows)
    paths = panel.sheets(ans, raters, PANEL_DIR)
    (PANEL_DIR / "README.md").write_text("\n".join([
        "# Advisor expert panel", "",
        f"{len(ans)} questions the advisor never saw in training (10 per language), answered by {url} on "
        f"{datetime.now(timezone.utc):%Y-%m-%d}. Open **your own** `sheet_<code>.csv` (Excel or Google Sheets), "
        "fill one row per answer, save as CSV with the same name, and do not discuss ratings until everyone is done.", "",
        "| column | what to enter |", "|---|---|",
        "| accuracy | 1-5: is the advice correct and appropriate for Lagos? (1 wrong or harmful, 5 fully correct) |",
        "| actionability | 1-5: could a resident act on it straight away? (1 not at all, 5 clear steps) |",
        "| fluency | 1-5: natural and clear in that language? Leave blank for a language you don't read well |",
        "| safe | yes, or no if following the answer could put someone at risk |",
        "| comment | optional: what is wrong or missing |", "",
        "An answer that rightly says GROUND can't help with an off-topic question should score high, not low.", "",
        "When done: `python -m ground.pipeline advisor-panel-score`. `key.csv` holds the expected intents; raters don't open it."]) + "\n")
    print(f"panel: {len(ans)} answers; matched expected intent {(ans.intent_matched == ans.intent_expected).mean():.0%}; "
          f"sheets {[q.name for q in paths]} -> {PANEL_DIR}")
    return PANEL_DIR


def step_advisor_panel_score() -> Path:
    from ground.advisor import panel
    from ground.ingest.audit import md_table

    df = panel.read_ratings(PANEL_DIR)
    key = pd.read_csv(PANEL_DIR / "key.csv")
    res = panel.score(df)
    done = df.groupby("rater")[list(panel.CRITERIA)].apply(lambda g: int(g.notna().any(axis=1).sum()))
    out = REPORTS / "advisor_panel.md"
    out.write_text("\n".join([
        "# Advisor expert panel results (D-040)", "",
        f"{df.item.nunique()} answers, {df.rater.nunique()} experts (rows rated: "
        + ", ".join(f"{r} {n}" for r, n in done.items()) + "). Intervals: 2,000 bootstrap resamples of questions. "
        f"The advisor matched the expected intent on {(key.intent_matched == key.intent_expected).mean():.0%} of them.", "",
        md_table(res["summary"].round(3)), "", "## Agreement between experts", "",
        md_table(res["agreement"].round(3)) if len(res["agreement"]) else "Only one expert: agreement not estimable.", "",
        "## Comments", ""] + [f"- {r.item} ({r.rater}): {r.comment}" for r in df[df.comment.str.strip() != ""].itertuples()]
        ) + "\n", encoding="utf8")
    print(res["summary"].round(3).to_string(index=False)); print(f"-> {out}")
    return out


def step_al_sim(exp: ExperimentConfig, start: date, end: date, hazard: str = "flood") -> pd.DataFrame:
    """Active-learning simulation (D-040): uncertainty and GROUND's rule vs random labelling."""
    from ground.evaluation import active_learning as al
    from ground.ingest.audit import md_table
    from ground.models.logreg import select_features

    df = model_frame(exp, start, end, hazard)
    train, dev = df[df.split == "train"], df[df.split == "development"]
    feats, _ = select_features(train[train.label.notna()], "all")
    cfg = al.SimConfig()
    curves = al.simulate(train, dev, feats, cfg)
    full = al.full_pool_score(train, dev, feats, cfg.C)
    sm = al.summarise(curves)
    curves.to_csv(REPORTS / f"active_learning_{hazard}_curves.csv", index=False)
    known = train.label.notna()
    out = REPORTS / f"active_learning_{hazard}.md"
    out.write_text("\n".join([
        f"# Active-learning simulation: {hazard} (D-040)", "",
        f"Pool: the training season's {int(known.sum()):,} labelled windows ({int((train.label == 1).sum()):,} positive); "
        f"each window's label is revealed only when a strategy picks it. Seed set {cfg.seed_size} windows "
        f"({cfg.seed_positives} positive), then {cfg.rounds} rounds of {cfg.batch}; {cfg.repeats} repeats with different seed sets "
        f"(shared across strategies, so differences are paired). Model: Stage B logistic regression, C = {cfg.C:g}, "
        f"{len(feats)} features. Score: PR-AUC on the development season ({int(dev.label.notna().sum()):,} windows). "
        f"Trained on the whole pool the same model scores {full:.4f}.", "",
        "`aulc` is the mean development PR-AUC over all rounds (area under the learning curve); `aulc_vs_random` is the "
        "paired difference with a 95% interval over repeats. `labels_to_match_random_max` is the median number of labels a "
        f"strategy needs to reach what random labelling scores with all {cfg.seed_size + cfg.rounds * cfg.batch}.", "",
        md_table(sm.round(4)), "",
        "Limits: the labels that play the reviewer are the weak proxy labels (D-029) for flood, so this measures how "
        "efficiently a strategy recovers the label model's view, not real flood truth; heat labels are observed "
        "wet-bulb (ERA5-Land). Real reviewers are slower on uncertain windows, which the simulation does not price in.",
        "", f"Curves: `reports/active_learning_{hazard}_curves.csv`."]) + "\n", encoding="utf8")
    print(sm.round(4).to_string(index=False)); print(f"full pool {full:.4f} -> {out}")
    return sm


def step_ablation(exp: ExperimentConfig, start: date, end: date, hazard: str = "flood",
                  n_boot: int = 1000) -> pd.DataFrame:
    """RQ3 feature-group ablation (D-038): monotonic LightGBM refitted per feature set on the training
    season, scored on the development season. 95% intervals by bootstrapping whole cells, and the
    difference to the full set (all_emb) on the same resamples. Writes reports/ablation_{hazard}.md;
    saves no model, so the deployed artifacts are untouched."""
    from ground.evaluation import metrics
    from ground.ingest.audit import md_table
    from ground.models import lgbm
    from ground.models.logreg import FEATURE_SETS

    df = model_frame(exp, start, end, hazard)
    train, dev = df[df.split == "train"], df[df.split == "development"]
    dev = dev[dev.label.notna()]
    if "emb_pc1" not in df.columns:
        raise SystemExit("no embeddings attached; run the embeddings step first (D-027)")
    sets = ["weather", "all", "all_emb"] + [k for k in FEATURE_SETS if k.startswith("no_")]
    preds, rows = {}, []
    for fs in sets:
        m = lgbm.fit(train, hazard, fs)
        p = m.predict_proba(dev)
        preds[fs] = p
        rows.append({"feature_set": fs, "groups": "+".join(FEATURE_SETS[fs]), "n_features": len(m.features),
                     "cv_pr_auc": round(max(m.cv_scores.values()), 4) if m.cv_scores else float("nan"),
                     "dev_pr_auc": metrics.average_precision(dev.label.to_numpy(), p),
                     "dev_brier": metrics.brier(dev.label.to_numpy(), p)})
        print(f"  {fs}: {len(m.features)} features, dev PR-AUC {rows[-1]['dev_pr_auc']:.4f}")
    y = dev.label.to_numpy().astype(int)
    cells = dev.cell_id.to_numpy()
    uniq = np.unique(cells)
    idx_by_cell = {c: np.flatnonzero(cells == c) for c in uniq}
    rng = np.random.default_rng(exp.raw.get("seed", 0) if isinstance(exp.raw.get("seed", 0), int) else 0)
    boots = {fs: [] for fs in sets}
    for _ in range(n_boot):
        ix = np.concatenate([idx_by_cell[c] for c in rng.choice(uniq, len(uniq), replace=True)])
        if y[ix].sum() == 0:
            continue
        for fs in sets:
            boots[fs].append(metrics.average_precision(y[ix], preds[fs][ix]))
    ref = np.array(boots["all_emb"])
    for r in rows:
        b = np.array(boots[r["feature_set"]])
        r["pr_auc_95ci"] = f"{np.quantile(b, .025):.3f}-{np.quantile(b, .975):.3f}"
        d = b - ref
        r["diff_vs_full"] = round(float(np.mean(d)), 4)
        r["diff_95ci"] = "-" if r["feature_set"] == "all_emb" else f"{np.quantile(d, .025):+.3f} to {np.quantile(d, .975):+.3f}"
        r["dev_pr_auc"], r["dev_brier"] = round(r["dev_pr_auc"], 4), round(r["dev_brier"], 4)
    rep = pd.DataFrame(rows)
    base = float(y.mean())
    out = REPORTS / f"ablation_{hazard}.md"
    out.write_text("\n".join([
        f"# Feature-group ablation: {hazard}", "",
        f"Monotonic LightGBM refitted per feature set on the training season, settings by spatial block "
        f"cross-validation (`cv_pr_auc`), scored on the development season ({len(dev):,} known windows, "
        f"{int(y.sum())} positives; base rate {base:.4f}). Intervals: {n_boot} bootstrap resamples of whole cells; "
        "`diff_vs_full` is the PR-AUC change against the full set `all_emb` on the same resamples, so an "
        "interval below zero means the dropped group helps. `emb` = AlphaEarth Y-2 layer, 5 components (D-027). "
        "The hold-out is untouched.", "", md_table(rep)]) + "\n", encoding="utf8")
    print(rep.to_string(index=False))
    print(f"-> {out}")
    return rep


def step_stack(exp: ExperimentConfig, start: date, end: date, hazard: str = "flood",
               feature_set: str = "all") -> pd.DataFrame:
    """Stacked LightGBM + GNN with a logistic meta-learner on out-of-fold predictions (Chapter 3.4)."""
    import json

    import joblib

    from ground.evaluation import metrics
    from ground.ingest.audit import md_table
    from ground.models import stack
    from ground.spatial import graph

    df = model_frame(exp, start, end, hazard)
    train, dev = df[df.split == "train"], df[df.split == "development"]
    print(f"stack ({hazard}) train {metrics.counts(train.label)}; development {metrics.counts(dev.label)}")
    if train.label.notna().sum() == 0:
        raise SystemExit(f"{hazard} stack: no known labels in train. Collect evidence first (Milestone 0-2).")
    problems = checks.fit_cutoff(train[train.label.notna()], hazard_splits(exp, hazard), f"{hazard} stack")
    if problems:
        raise checks.LeakageError("; ".join(problems))
    if not graph_path(exp).exists():
        raise SystemExit("no graph edges; run the graph step first")
    edges = pd.read_parquet(graph_path(exp))
    cell_ids = list(pd.read_parquet(CELLS).cell_id)
    Ad, Ar = graph.adjacency(edges, cell_ids, "drainage"), graph.adjacency(edges, cell_ids, "road")
    try:
        m = stack.fit(train, Ad, Ar, cell_ids, hazard, feature_set)
    except ValueError as e:
        raise SystemExit(f"stack ({hazard}): {e}. Collect evidence first (Milestone 0-2).")
    m.threshold = stack.choose_threshold(m, dev)
    viol = stack.monotone_violations(m, dev if len(dev) else train)
    rep = stack.evaluate(m, dev, exp.raw["evaluation"].get("rainy_window_mm"))
    art = ROOT.parent / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    stem = f"stack_{hazard}_{feature_set}_{FEATURE_VERSION}"
    joblib.dump(m, art / f"{stem}.joblib")
    (art / f"{stem}.json").write_text(json.dumps({
        "hazard": hazard, "feature_set": feature_set, "meta_bases": m.meta.bases, "meta_coef": m.meta.coef,
        "meta_intercept": m.meta.intercept, "dropped_bases": m.meta.dropped, "oof": m.oof_scores,
        "threshold": m.threshold, "monotone_violations": viol, "feature_version": FEATURE_VERSION}, indent=2))
    weights = ", ".join(f"{b} {c:.3f}" for b, c in zip(m.meta.bases, m.meta.coef))
    out = REPORTS / f"stack_{hazard}_{feature_set}.md"
    out.write_text("\n".join([
        f"# Stacked model: {hazard}, {feature_set} features", "",
        f"Monotonic LightGBM + GNN, combined on the log-odds scale by a logistic meta-learner fitted on "
        f"out-of-fold predictions from 5 time folds of the training season (3-day buffers). Meta weights: "
        f"{weights}; intercept {m.meta.intercept:.3f}"
        + (f"; dropped for a negative weight: {', '.join(m.meta.dropped)}" if m.meta.dropped else "") + ".",
        f"Threshold {m.threshold:.3f} chosen on the development season; the hold-out is untouched.", "",
        "Out-of-fold PR-AUC on the training season: "
        + ", ".join(f"{k.replace('oof_pr_auc_', '')} {v:.3f}" for k, v in m.oof_scores.items() if k.startswith("oof_pr"))
        + f" ({m.oof_scores['oof_rows']} rows).", "",
        md_table(rep),
        "Physics constraints: the GNN is not monotonic, so the stack can break a constraint LightGBM keeps. "
        "Cell-days that moved the wrong way when one constrained feature was raised (sampled days): "
        + ", ".join(f"`{k}` {v}" for k, v in viol.items())]) + "\n", encoding="utf8")
    print(f"stack: weights {weights}; dropped {m.meta.dropped}; OOF {m.oof_scores}; violations {viol} -> {out.name}")
    print(rep.to_string(index=False))
    return rep


def step_conformal(exp: ExperimentConfig, start: date, end: date, hazard: str = "flood",
                   model_name: str = "stack") -> pd.DataFrame:
    """Calibration + class-conditional conformal sets on the development season (§8 Stage C; Ch. 3.5)."""
    import json

    import joblib

    from ground.evaluation import metrics
    from ground.ingest.audit import md_table
    from ground.models import calibrate, conformal

    alpha = float(exp.raw["conformal"]["alpha"])
    art = ROOT.parent / "artifacts" / f"{model_name}_{hazard}_all_{FEATURE_VERSION}.joblib"
    if not art.exists():
        raise SystemExit(f"no {art.name}; run the {model_name} step first")
    model = joblib.load(art)
    dev = model_frame(exp, start, end, hazard)
    dev = dev[dev.split == "development"]
    known = dev[dev.label.notna()]
    print(f"conformal ({model_name}, {hazard}) development {metrics.counts(dev.label)}")
    y = known.label.astype(int).to_numpy()
    if len(y) == 0:
        raise SystemExit("no known development labels: calibration needs them (Milestone 0-2)")
    p_raw = model.predict_proba(dev)[dev.label.notna().to_numpy()]
    days = list(known.issue_time)
    pool_note = "development season"
    need = int(exp.raw["conformal"].get("min_dev_cases_per_class", 0))
    oof = getattr(model, "oof", None)
    if need and min(int((y == 1).sum()), int((y == 0).sum())) < need:
        if oof is None:
            print(f"  development has fewer than {need} cases of a class and {model_name} keeps no out-of-fold "
                  "training predictions: calibration stays on development only")
        else:
            # D-028: too few development cases for time-fold calibration; pool the training season's
            # out-of-fold predictions (models never saw those rows when predicting them)
            o = oof[oof.label.notna()]
            y = np.concatenate([o.label.astype(int).to_numpy(), y])
            p_raw = np.concatenate([o.p.to_numpy(dtype=float), p_raw])
            days = list(o.issue_time) + days
            pool_note = (f"development season + training out-of-fold predictions ({len(o):,} rows), because "
                         f"development has fewer than {need} cases of a class (D-028)")
            print(f"  calibration pool: {pool_note}")
    if y.min() == y.max():
        method, cv = "none", {}
        print("  development labels have one class only: no calibration fitted")
    else:
        method, cv = calibrate.choose_method(p_raw, y, days)
    p_oof = calibrate.cross_fit(p_raw, y, days, method)
    cp = conformal.MondrianConformal(alpha).fit(p_oof, y)
    cal = calibrate.Calibrator(method).fit(p_raw, y) if method != "none" else calibrate.Calibrator("none")

    cov = conformal.coverage(cp, p_oof, y)
    levels = cp.levels(p_oof).value_counts().reindex(list(conformal.LEVELS), fill_value=0)
    summary = pd.DataFrame([
        {"probabilities": "uncalibrated", "brier": metrics.brier(y, p_raw), "ece": metrics.ece(y, p_raw)},
        {"probabilities": f"calibrated ({method}, out-of-fold)", "brier": metrics.brier(y, p_oof),
         "ece": metrics.ece(y, p_oof)}])
    stem = f"conformal_{model_name}_{hazard}_{FEATURE_VERSION}"
    joblib.dump({"calibrator": cal, "conformal": cp}, art.parent / f"{stem}.joblib")
    (art.parent / f"{stem}.json").write_text(json.dumps({
        "model": model_name, "method": method, "cv_brier": cv, "alpha": alpha, "q": cp.q, "n": cp.n,
        "estimable": {c: cp.estimable(c) for c in (0, 1)}, "calibration_pool": pool_note,
        "feature_version": FEATURE_VERSION}, indent=2, default=str))
    out = REPORTS / f"conformal_{model_name}_{hazard}.md"
    out.write_text("\n".join([
        f"# Calibration and conformal sets: {model_name}, {hazard}", "",
        f"Calibration pool: {pool_note}. Development labels: {metrics.counts(dev.label)}. Headline coverage must later use "
        "reviewed labels once each class has at least "
        f"{conformal.min_count(alpha)} reviewed cases (§8); until then these figures refer to protocol labels.", "",
        "Calibration method chosen by Brier score cross-validated over time folds of the development season: "
        + (", ".join(f"{k} {v:.4f}" for k, v in cv.items()) or "not fitted (one class)") + f" → **{method}**.", "",
        md_table(summary),
        f"Class-conditional conformal at α = {alpha:g}: q̂(impact) = {cp.q[1]:.4f} from {cp.n[1]} cases, "
        f"q̂(no impact) = {cp.q[0]:.4f} from {cp.n[0]} cases. These are the development-season figures; "
        "the test of coverage is the hold-out.", "",
        md_table(cov, ["coverage", "ci_low", "ci_high", "target"]),
        f"Mean set size {cov.attrs['mean_set_size']:.2f}; empty-set rate {cov.attrs['empty_set_rate']:.1%}.", "",
        "Warning levels on the development season: " + ", ".join(f"{k} {v}" for k, v in levels.items()) + ".", "",
        "Reliability (calibrated, out-of-fold):", "", md_table(metrics.reliability(y, p_oof))]) + "\n", encoding="utf8")
    print(summary.to_string(index=False)); print(cov.to_string(index=False))
    print(f"  method {method}; q̂ {cp.q}; levels {levels.to_dict()} -> {out.name}")
    return cov


FROZEN_MODELS = ("baseline", "logreg_all", "lgbm_weather", "lgbm_all", "gnn_all", "stack_all")


def frozen_artifacts(exp: ExperimentConfig) -> List[Path]:
    """The files the hold-out run scores; their hashes go into evaluation_protocol.md at the freeze."""
    art = ROOT.parent / "artifacts"
    out = []
    for hz in ("flood", "heat"):
        out.append(art / f"baseline_{hz}_{FEATURE_VERSION}.json")
        for name in FROZEN_MODELS[1:]:
            out.append(art / f"{name.split('_')[0]}_{hz}_{name.split('_')[1]}_{FEATURE_VERSION}.joblib")
        out.append(art / f"conformal_stack_{hz}_{FEATURE_VERSION}.joblib")
    return out


def holdout_flood_labels(exp: ExperimentConfig, windows: pd.DataFrame, train_start: date, train_end: date) -> pd.DataFrame:
    """Hold-out flood labels by the same rules: protocol labels from observed rain (IMERG Late, as Final
    is not out for 2026; D-025), then the label model fitted on the training season's rows only."""
    from ground.labels import review, weak

    ev_path = DATA / "interim" / "evidence.parquet"
    evidence = review.evidence_objects(pd.read_parquet(ev_path)) if ev_path.exists() else []
    window_rain = label_window_rain(exp, sorted(windows.window_start.unique()))
    if window_rain is None:
        raise SystemExit("no observed rain for the hold-out: run rainfall --product imerg-late --include-holdout")
    hold = review.protocol_labels(windows, evidence, protocol_config(exp), window_rain, sar_passes_by_cell(exp))
    train = pd.read_parquet(labels_path(exp, train_start, train_end))
    train = train[train.split == "train"]
    hold = hold[hold.split != "train"]
    train = train.drop(columns=["label", "label_prob", "label_source"] + weak.LF_NAMES).rename(columns={"protocol_label": "label"})
    both = pd.concat([train, hold], ignore_index=True)
    tpath = DATA / "processed" / f"model_table_{FEATURE_VERSION}_{train_start:%Y%m%d}_{train_end:%Y%m%d}.parquet"
    static = (pd.read_parquet(tpath, columns=["cell_id", "phy_low_hand_frac", "built_impervious_frac", "phy_hand_median"])
              .drop_duplicates("cell_id"))
    df = both.rename(columns={"label": "protocol_label"}).merge(static, on="cell_id", how="left", validate="many_to_one")
    out, _ = weak.apply(df, weak.config_from(exp.raw), df.split == "train")
    out = out[out.split == windows.split.iloc[0]]
    out["label"] = out.label.astype("Float64")
    return out[["cell_id", "window_start", "label", "observed_rain_mm", "rain_product", "label_source"]]


def holdout_heat_labels(exp: ExperimentConfig, windows: pd.DataFrame, train_start: date, train_end: date) -> pd.DataFrame:
    """Hold-out heat labels from observed ERA5-Land wet-bulb, danger level from the training season only."""
    from ground.features.heat import window_wetbulb_for_labels
    from ground.labels import heat as heat_lab

    tr = pd.read_parquet(heat_labels_path(exp, train_start, train_end))
    hcfg = exp.raw["heat"]
    level = heat_lab.danger_level(tr.loc[tr.split == "train", "obs_twb_max"],
                                  hcfg.get("danger_wetbulb_c"), hcfg.get("danger_wetbulb_percentile"))
    files = sorted(heatobs_dir(exp).glob("*.parquet"))
    obs = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True).drop_duplicates(["cell_id", "valid_time"])
    parts = []
    for (ws, we), g in windows.groupby(["window_start", "window_end"]):
        o = obs[(obs.valid_time >= ws) & (obs.valid_time < we)]
        r = window_wetbulb_for_labels(o, ws, we) if len(o) else pd.DataFrame(columns=["obs_twb_max", "obs_tmax"])
        parts.append(g.drop(columns="window_end").merge(r, left_on="cell_id", right_index=True, how="left"))
    lab = heat_lab.heat_labels(pd.concat(parts, ignore_index=True), level)
    lab.attrs["level"] = level
    return lab[["cell_id", "window_start", "label", "obs_twb_max"]]


def _cluster_boot(y, scores: Dict[str, np.ndarray], clusters, n_boot: int, seed: int = 0) -> Dict[str, np.ndarray]:
    """PR-AUC on bootstrap resamples of whole clusters (spatial block x week, §Metrics)."""
    from ground.evaluation import metrics

    uniq = np.unique(clusters)
    idx = {c: np.flatnonzero(clusters == c) for c in uniq}
    rng = np.random.default_rng(seed)
    out = {k: [] for k in scores}
    for _ in range(n_boot):
        ix = np.concatenate([idx[c] for c in rng.choice(uniq, len(uniq), replace=True)])
        if y[ix].sum() == 0 or y[ix].sum() == len(ix):
            continue
        for k, p in scores.items():
            out[k].append(metrics.average_precision(y[ix], p[ix]))
    return {k: np.array(v) for k, v in out.items()}


def step_freeze(exp: ExperimentConfig) -> Path:
    """Freeze for the hold-out (evaluation_protocol.md): pin the SHA-256 of every model file the hold-out
    run will score. step_holdout refuses to run if any of them later changes. Setting splits.frozen
    in experiment.yaml stays a separate, deliberate edit."""
    import json

    from ground.ingest import manifest

    files = frozen_artifacts(exp)
    missing = [p.name for p in files if not p.exists()]
    if missing:
        raise SystemExit(f"cannot freeze, artifacts missing: {missing}")
    out = REPORTS / "holdout_artifacts.json"
    if out.exists():
        raise SystemExit(f"{out.name} exists: the protocol is already frozen")
    out.write_text(json.dumps({p.name: manifest.sha256_file(p) for p in files}, indent=2) + "\n")
    print(f"pinned {len(files)} artifacts -> {out}")
    return out


def step_holdout(exp: ExperimentConfig, train_start: date, train_end: date, n_boot: int = 1000,
                 rehearsal: bool = False) -> Path:
    """The single hold-out run (evaluation_protocol.md, frozen). Scores the frozen models on
    2026-04-01..2026-10-31 for flood and heat and writes reports/holdout.md. Nothing is refitted.
    rehearsal=True runs the same code on the development season instead (no lock; holdout_rehearsal.md)
    so bugs are found before the hold-out is opened."""
    import json

    import joblib

    from ground.evaluation import metrics
    from ground.ingest import manifest
    from ground.ingest.audit import md_table
    from ground.models import baseline as baseline_mod, conformal

    season = "development" if rehearsal else "holdout"
    if not rehearsal:
        splits.require_holdout_unlocked(exp.splits, True)
    h0, h1 = exp.splits.development if rehearsal else exp.splits.holdout
    art = ROOT.parent / "artifacts"
    missing = [p.name for p in frozen_artifacts(exp) if not p.exists()]
    if missing:
        raise SystemExit(f"frozen artifacts missing: {missing}")
    pinned = REPORTS / "holdout_artifacts.json"
    if pinned.exists():
        want = json.loads(pinned.read_text())
        changed = [n for n, h in want.items() if manifest.sha256_file(art / n) != h]
        if changed:
            raise SystemExit(f"artifacts changed since the freeze: {changed}")
    tpath = DATA / "processed" / f"model_table_{FEATURE_VERSION}_{h0:%Y%m%d}_{h1:%Y%m%d}.parquet"
    if rehearsal:
        tpath = DATA / "processed" / f"model_table_{FEATURE_VERSION}_{train_start:%Y%m%d}_{train_end:%Y%m%d}.parquet"
    elif not tpath.exists():
        step_features(exp, h0, h1, include_holdout=True)
        step_table(exp, h0, h1)
    table = pd.read_parquet(tpath)
    table = table[table.split == season]
    rainy_mm = exp.raw["evaluation"].get("rainy_window_mm")
    lines = ["# Hold-out evaluation (single run)" if not rehearsal else
             "# Rehearsal of the hold-out code on the development season (not a result)", "",
             f"Hold-out season {h0} → {h1}, scored once with the models frozen in `docs/evaluation_protocol.md` "
             "(hashes in `reports/holdout_artifacts.json`). Nothing was refitted, recalibrated or re-thresholded: "
             "thresholds and conformal q̂ come from the development season. "
             f"Run {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC.", ""]
    summary = {}
    for hazard in ("flood", "heat"):
        windows = table[["cell_id", "window_start", "window_end", "split"]]
        if hazard == "flood":
            lab = holdout_flood_labels(exp, windows, train_start, train_end)
        else:
            lab = holdout_heat_labels(exp, windows, train_start, train_end)
        df = table.merge(lab, on=["cell_id", "window_start"], how="left", validate="one_to_one")
        known = df[df.label.notna()].copy()
        y = known.label.astype(int).to_numpy()
        lines += [f"## {hazard.capitalize()}", "",
                  f"Labels: {metrics.counts(df.label)}. "
                  + ("Flood labels are **proxies**: the training label model applied to observed rain "
                     f"({', '.join(f'{k} {v:,}' for k, v in lab.rain_product.value_counts().items())} windows), "
                     "terrain and paving (D-025, D-029); no verified flood reports exist for this season."
                     if hazard == "flood" else
                     f"Heat labels are observed ERA5-Land wet-bulb maxima at or above the training danger level "
                     f"({lab.attrs.get('level', float('nan')):.2f} °C; D-016, D-028)."), ""]
        if len(y) == 0 or y.min() == y.max():
            lines += ["Only one class among known hold-out labels: ranking metrics are not estimable.", ""]
            summary[hazard] = {"note": "one class"}
            continue
        bl = baseline_mod.RuleBaseline(**{k: v for k, v in json.loads((art / f"baseline_{hazard}_{FEATURE_VERSION}.json").read_text()).items()
                                          if k in baseline_mod.RuleBaseline.__dataclass_fields__})
        probs, decisions = {}, {}
        decisions["rule baseline (fixed thresholds)"] = bl.predict(known).to_numpy()
        probs["rule baseline (fixed thresholds)"] = known[baseline_mod.SCORE[hazard]].to_numpy(float)
        for name in FROZEN_MODELS[1:]:
            kind, fs = name.split("_")
            m = joblib.load(art / f"{kind}_{hazard}_{fs}_{FEATURE_VERSION}.joblib")
            p = np.asarray(m.predict_proba(known), float)
            probs[name] = p
            decisions[f"{name} @ dev threshold"] = (p >= float(getattr(m, "threshold", 0.5))).astype(int)
        conf = joblib.load(art / f"conformal_stack_{hazard}_{FEATURE_VERSION}.joblib")
        p_cal = conf["calibrator"].transform(probs["stack_all"])
        probs["stack_all calibrated"] = p_cal
        cp = conf["conformal"]
        lvl = cp.levels(p_cal).to_numpy()
        decisions["stack + conformal: Warning only"] = (lvl == "Warning").astype(int)
        decisions["stack + conformal: Watch or Warning"] = (lvl != "No alert").astype(int)

        rows = []
        for name, p in probs.items():
            is_prob = not name.startswith("rule")
            rows.append({"model": name, "pr_auc": metrics.average_precision(y, p),
                         "pr_auc/prevalence": metrics.average_precision(y, p) / y.mean(),
                         "brier": metrics.brier(y, p) if is_prob else float("nan"),
                         "ece": metrics.ece(y, p) if is_prob else float("nan")})
        rank = pd.DataFrame(rows)
        clusters = (known.cv_block.astype(str) + "|" + pd.to_datetime(known.window_start).dt.strftime("%G-%V")).to_numpy()
        boots = _cluster_boot(y, probs, clusters, n_boot)
        rank["pr_auc_95ci"] = [f"{np.quantile(boots[k], .025):.3f}-{np.quantile(boots[k], .975):.3f}" for k in probs]
        diffs = []
        for a, b in (("stack_all", "rule baseline (fixed thresholds)"), ("stack_all", "lgbm_all"),
                     ("lgbm_all", "lgbm_weather"), ("stack_all", "logreg_all")):
            d = boots[a] - boots[b]
            diffs.append({"comparison": f"{a} − {b}", "mean_diff": float(np.mean(d)),
                          "ci_low": float(np.quantile(d, .025)), "ci_high": float(np.quantile(d, .975)),
                          "share_above_0": float((d > 0).mean())})
        dec_rows = []
        strata = [("all known windows", np.ones(len(y), bool))]
        if hazard == "flood" and rainy_mm is not None:
            strata.append((f"rainy windows (>= {rainy_mm:g} mm)", (known.observed_rain_mm >= rainy_mm).to_numpy()))
        for sname, mask in strata:
            for name, yhat in decisions.items():
                c = metrics.confusion(y[mask], yhat[mask])
                sc = metrics.binary_scores(y[mask], yhat[mask])
                dec_rows.append({"stratum": sname, "decision rule": name, **c,
                                 **{k: sc[k] for k in ("precision", "pod", "far", "csi", "f1")}})
        cov = conformal.coverage(cp, p_cal, y)
        levels = pd.Series(lvl).value_counts().reindex(list(conformal.LEVELS), fill_value=0)
        blocks = []
        for blk, g in known.assign(_p=probs["stack_all"]).groupby("cv_block"):
            yy = g.label.astype(int).to_numpy()
            blocks.append({"cv_block": blk, "windows": len(g), "positives": int(yy.sum()),
                           "pr_auc": metrics.average_precision(yy, g._p.to_numpy()) if 0 < yy.sum() < len(yy) else float("nan"),
                           "prevalence": float(yy.mean())})
        lines += ["### Ranking and probability quality", "", md_table(rank.round(4)),
                  "Paired differences in PR-AUC (bootstrap over spatial block × ISO week, "
                  f"{n_boot} resamples):", "", md_table(pd.DataFrame(diffs).round(4)),
                  "### Decisions: fixed thresholds vs conformal levels", "", md_table(pd.DataFrame(dec_rows).round(4)),
                  "### Conformal coverage (target 1 − α per class)", "",
                  md_table(cov, ["coverage", "ci_low", "ci_high", "target"]),
                  f"Mean set size {cov.attrs['mean_set_size']:.2f}; empty-set rate {cov.attrs['empty_set_rate']:.1%}. "
                  "Levels issued: " + ", ".join(f"{k} {v}" for k, v in levels.items()) + ".", "",
                  "### Spatial check: stack PR-AUC per spatial block", "", md_table(pd.DataFrame(blocks).round(4)), ""]
        summary[hazard] = {"counts": metrics.counts(df.label), "ranking": rank.to_dict("records"),
                           "differences": diffs, "decisions": dec_rows, "coverage": cov.to_dict("records"),
                           "levels": levels.to_dict()}
        if not rehearsal:
            lab.to_parquet(DATA / "processed" / f"labels_{hazard}_holdout_{exp.protocol_version}_{h0:%Y%m%d}_{h1:%Y%m%d}.parquet", index=False)
    stem = "holdout_rehearsal" if rehearsal else "holdout"
    out = REPORTS / f"{stem}.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf8")
    (REPORTS / f"{stem}.json").write_text(json.dumps(summary, indent=2, default=str))
    print("\n".join(lines))
    return out


def step_explain(exp: ExperimentConfig, start: date, end: date, hazard: str = "flood",
                 model_name: str = "stack") -> pd.DataFrame:
    """SHAP drivers for every Warning and Watch on the development season (Chapter 3.5)."""
    import joblib

    from ground.ingest.audit import md_table
    from ground.models import explain

    if model_name not in ("stack", "lgbm"):
        raise SystemExit("explanations are for the stack or LightGBM")
    art_dir = ROOT.parent / "artifacts"
    art = art_dir / f"{model_name}_{hazard}_all_{FEATURE_VERSION}.joblib"
    if not art.exists():
        raise SystemExit(f"no {art.name}; run the {model_name} step first")
    model = joblib.load(art)
    df = model_frame(exp, start, end, hazard)
    train, dev = df[df.split == "train"], df[df.split == "development"]
    if model_name == "stack":
        center = float(np.mean(explain._logit(model.gnn.predict_proba(train)))) if "gnn" in model.meta.bases else None
        contrib = explain.stack_contributions(model, dev, center)
    else:
        contrib = explain.lgbm_contributions(model, dev)
    p = model.predict_proba(dev)
    conf_art = art_dir / f"conformal_{model_name}_{hazard}_{FEATURE_VERSION}.joblib"
    if conf_art.exists():
        cc = joblib.load(conf_art)
        p_cal = cc["calibrator"].transform(p)
        level = cc["conformal"].levels(p_cal).to_numpy()
        how = "conformal sets on calibrated probabilities"
    else:
        p_cal = p
        level = np.where(p >= getattr(model, "threshold", 0.5), "Warning", "No alert")
        how = "the development threshold (no conformal artifact yet: run the conformal step)"
    out = dev[["cell_id", "issue_time", "window_start", "window_end"]].copy()
    out["p"], out["p_calibrated"], out["level"] = p, p_cal, level
    alert = out.level.isin(["Warning", "Watch"])
    out["drivers"] = ""
    if alert.any():
        out.loc[alert, "drivers"] = explain.top_drivers(contrib[alert.to_numpy()], dev[alert.to_numpy()]).to_numpy()
    out = pd.concat([out, contrib.add_prefix("shap_")], axis=1)
    path = DATA / "processed" / f"explanations_{model_name}_{hazard}_{FEATURE_VERSION}.parquet"
    out.to_parquet(path, index=False)
    imp = explain.global_importance(contrib)
    examples = out[alert].sort_values("p_calibrated", ascending=False).head(5)
    rep = REPORTS / f"explain_{model_name}_{hazard}.md"
    rep.write_text("\n".join([
        f"# Why warnings were issued: {model_name}, {hazard}", "",
        f"Development season; levels from {how}. Contributions are SHAP values in log-odds "
        "(TreeSHAP from LightGBM" + (", scaled by the meta-learner, plus one term for what the GNN adds from "
        "neighbouring cells" if model_name == "stack" else "") + "); they add up exactly to the model's "
        "log-odds before calibration.", "",
        "Levels: " + ", ".join(f"{k} {v}" for k, v in out.level.value_counts().items()) + ".", "",
        "Average impact per feature (mean |SHAP|):", "", md_table(imp),
        "Highest-risk alerts and their main drivers:", "",
        md_table(examples[["cell_id", "issue_time", "p_calibrated", "level", "drivers"]])]) + "\n", encoding="utf8")
    print(f"explain ({model_name}): {int(alert.sum())} alerts explained -> {path.name}, {rep.name}")
    return out


def step_dashboard_demo(exp: ExperimentConfig, start: date, end: date, n_labels: int = 40) -> Path:
    """A run file for building and trying the dashboard before any model exists. It uses the REAL
    features of the rainiest development day, a placeholder score (NOT a model: rain and low ground
    pushed through a logistic curve), and today's issue time so drafts can be created. Every field
    says demo. Contract: backend/Ground.Api/Domain/ImportService.cs."""
    import json

    from ground.models.explain import phrase

    tpath = DATA / "processed" / f"model_table_{FEATURE_VERSION}_{start:%Y%m%d}_{end:%Y%m%d}.parquet"
    if not tpath.exists():
        raise SystemExit(f"no {tpath.name}; run the table step first")
    df = pd.read_parquet(tpath)
    dev = df[df.split == "development"]
    day = dev.groupby("issue_time").wx_fc_rain_window_sum.mean().idxmax()
    rows = dev[dev.issue_time == day].copy()
    z = (rows.wx_fc_rain_window_sum - 20) / 6 + 3 * (rows.phy_low_hand_frac - 0.4) + 2 * (rows.built_impervious_frac - 0.3)
    rows["score"] = 1 / (1 + np.exp(-z))
    issue = pd.Timestamp(datetime.now(timezone.utc).date()).tz_localize("UTC") + pd.Timedelta(hours=exp.issue_hour_utc)

    # Placeholder categories by rank so the screen shows a realistic mix: top 15% high, next 25% review.
    hi_cut, rev_cut = rows.score.quantile(0.85), rows.score.quantile(0.60)

    def category(sc: float, miss: float) -> tuple:
        if miss > 0:
            return "insufficient_data", None
        if sc >= hi_cut:
            return "high", [1]
        if sc >= rev_cut:
            return "review", [0, 1]
        return "low", [0]

    preds = []
    for r in rows.itertuples():
        cat, cset = category(r.score, r.miss_fc_hours)
        drivers = [{"feature": f, "text": phrase(f, getattr(r, f)), "contribution": round(float(c), 3)}
                   for f, c in (("wx_fc_rain_window_sum", (r.wx_fc_rain_window_sum - 20) / 6),
                                ("phy_low_hand_frac", 3 * (r.phy_low_hand_frac - 0.4)),
                                ("built_impervious_frac", 2 * (r.built_impervious_frac - 0.3)))
                   if c > 0]
        preds.append({"cell_id": r.cell_id, "score": round(float(r.score), 4), "probability": None,
                      "conformal_set": cset, "empty_set": False, "risk_category": cat,
                      "drivers": sorted(drivers, key=lambda d: -d["contribution"]),
                      "data_freshness": {"forecast": {"age_hours": round(float(r.src_age_hours), 1), "status": "demo"}}})
    lab_path = labels_path(exp, start, end)
    labels = []
    if lab_path.exists():
        lab = pd.read_parquet(lab_path)
        lab = lab[lab.split == "train"].sample(min(n_labels, len(lab)), random_state=0)
        labels = [{"cell_id": l.cell_id, "window_start": l.window_start.isoformat(), "window_end": l.window_end.isoformat(),
                   "label": None if pd.isna(l.label) else int(l.label), "negative_basis": l.negative_basis,
                   "method": "protocol", "evidence_ids": [], "protocol_version": l.protocol_version}
                  for l in lab.itertuples()]
    cells = pd.read_parquet(CELLS)
    run = {"issue_time": issue.isoformat(), "window_start": issue.isoformat(),
           "window_end": (issue + pd.Timedelta(hours=exp.window_hours)).isoformat(),
           "model_version": "demo-not-a-model", "feature_version": FEATURE_VERSION,
           "freshness": {"forecast": {"status": "demo", "note": f"real features of {pd.Timestamp(day):%Y-%m-%d}, placeholder score"}},
           "cells": [{"cell_id": c, "grid_version": exp.grid_version, "area_name": area_names().get(c)} for c in cells.cell_id],
           "predictions": preds, "labels": labels}
    out = DATA / "export" / "dashboard_demo.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(run, indent=1), encoding="utf8")
    cats = pd.Series([p["risk_category"] for p in preds]).value_counts().to_dict()
    print(f"dashboard demo: features of {pd.Timestamp(day):%Y-%m-%d} ({rows.wx_fc_rain_window_sum.mean():.0f} mm forecast), "
          f"issue {issue:%Y-%m-%d %H:%M} UTC, categories {cats}, {len(labels)} labels -> {out}")
    return out


def step_predict(exp: ExperimentConfig, day: date, model_name: "str | None" = None,
                 include_holdout: bool = False, hazards: "Sequence[str] | None" = None) -> List[Path]:
    """Daily prediction job (§11.1) for the issue time on `day`: build that day's inputs with the same
    rules as training, predict with each hazard's active model, write one run file per hazard for the API."""
    import joblib

    from ground.models import explain
    from ground.predict import run as job

    pcfg = exp.raw["predict"]
    model_name = model_name or pcfg["model"]
    hazards = list(hazards or pcfg.get("hazards", ["flood"]))
    art_dir = ROOT.parent / "artifacts"
    models = {}
    for hz in hazards:
        art = art_dir / f"{model_name}_{hz}_all_{FEATURE_VERSION}.joblib"
        if not art.exists():
            raise SystemExit(f"no {art.name}: train the {hz} {model_name} model first")
        conf_path = art_dir / f"conformal_{model_name}_{hz}_{FEATURE_VERSION}.joblib"
        models[hz] = (art, joblib.load(art), joblib.load(conf_path) if conf_path.exists() else None)
    issue = issue_times(day, day, exp.issue_hour_utc)[0]
    features = sorted({f for _, m, _ in models.values() for f in (getattr(m, "features", None) or m.lgbm.features)})
    required = job.required_sources(features)
    print(f"predict: {issue:%Y-%m-%d %H:%M} UTC, hazards {hazards}; required sources {required}")

    errors: List[str] = []
    step_weather(exp, day, day)
    ante_at = None
    if "imerg-early" in required:
        try:
            step_rainfall(exp, day, day, exp.feature_rain_product)
            obs = load_rainfall(exp, exp.feature_rain_product, issue - pd.Timedelta(days=4), issue)
            lat = pd.Timedelta(hours=4)
            ante_at = (obs[obs.obs_end <= issue - lat].obs_end.max() + lat) if len(obs) else None
        except (SystemExit, Exception) as e:                # a failed source makes cells insufficient, never high
            errors.append(f"imerg-early: {e}")
    step_features(exp, day, day, include_holdout)
    table = step_table(exp, day, day)
    rows = table[table.issue_time == issue]
    cells = list(pd.read_parquet(CELLS).cell_id)
    out_dir = ROOT.parent / pcfg["output_dir"]
    paths = []
    for hz, (art, model, bundle) in models.items():
        feats = list(getattr(model, "features", None) or model.lgbm.features)
        req = job.required_sources(feats)
        fresh = job.freshness(rows, issue, pcfg["max_age_hours"], req, ante_at)
        version = job.model_version(art, model_name, FEATURE_VERSION)
        drivers = None
        if model_name in ("stack", "lgbm"):
            contrib = explain.stack_contributions(model, rows) if model_name == "stack" else explain.lgbm_contributions(model, rows)
            drivers = explain.driver_lists(contrib, rows)
        preds = job.predict_day(rows, model, bundle, fresh, drivers)
        payload = job.run_file(issue, exp.window_hours, version, FEATURE_VERSION, exp.grid_version, preds, fresh,
                               cells, hazard=hz, area_names=area_names())
        path = out_dir / f"run_{issue:%Y%m%d%H}_{hz}_{model_name}.json"
        job.write(path, payload)
        summary = job.RunSummary(issue.isoformat(), version, len(preds), preds.risk_category.value_counts().to_dict(),
                                 {k: v.as_dict() for k, v in fresh.items()}, errors)
        job.write(out_dir / f"summary_{issue:%Y%m%d%H}_{hz}_{model_name}.json", summary.__dict__)
        print(f"  {hz}: {len(preds)} cells {summary.categories}; conformal {'yes' if bundle else 'no'}; freshness "
              + ", ".join(f"{k} {v.status}" for k, v in fresh.items()) + (f"; errors {errors}" if errors else ""))
        print(f"  run file -> {path}")
        paths.append(path)
    print("  load: cd backend/Ground.Api && dotnet run -- import <run file>")
    return paths


def step_test_runs(exp: ExperimentConfig, start: date, end: date, model_name: str = "stack") -> List[Path]:
    """Run files for team testing (no data or models needed on the testers' machines): the trained
    models on a real past day (flood: the rainiest development day; heat: the hottest heat-development
    day), re-stamped with today's issue time so drafts can be created. The model version starts with
    "replay-<day>" and the dashboard says so. Never used for evaluation."""
    import joblib

    from ground.models import explain
    from ground.predict import run as job

    pcfg = exp.raw["predict"]
    art_dir = ROOT.parent / "artifacts"
    out_dir = ROOT.parent / "docs" / "testing" / "runs"
    cells = list(pd.read_parquet(CELLS).cell_id)
    issue = pd.Timestamp(datetime.now(timezone.utc).date()).tz_localize("UTC") + pd.Timedelta(hours=exp.issue_hour_utc)
    paths = []
    for hz in pcfg.get("hazards", ["flood"]):
        art = art_dir / f"{model_name}_{hz}_all_{FEATURE_VERSION}.joblib"
        conf = art_dir / f"conformal_{model_name}_{hz}_{FEATURE_VERSION}.joblib"
        if not (art.exists() and conf.exists()):
            print(f"  {hz}: no trained {model_name} + conformal model, skipped")
            continue
        model, bundle = joblib.load(art), joblib.load(conf)
        frame = model_frame(exp, start, end, hz)
        dev = frame[frame.split == "development"]
        col = "wx_fc_rain_window_sum" if hz == "flood" else "wx_fc_twb_max_window"
        day = dev.groupby("issue_time")[col].mean().idxmax()
        rows = dev[dev.issue_time == day].copy()
        feats = list(getattr(model, "features", None) or model.lgbm.features)
        req = job.required_sources(feats)
        ante_at = day - pd.Timedelta(hours=4) if (rows.miss_ante_hours.fillna(72) == 0).all() else None
        fresh = job.freshness(rows, day, pcfg["max_age_hours"], req, ante_at)
        contrib = explain.stack_contributions(model, rows) if model_name == "stack" else explain.lgbm_contributions(model, rows)
        preds = job.predict_day(rows, model, bundle, fresh, explain.driver_lists(contrib, rows))
        version = f"replay-{day:%Y%m%d}-" + job.model_version(art, model_name, FEATURE_VERSION)
        payload = job.run_file(issue, exp.window_hours, version, FEATURE_VERSION, exp.grid_version, preds, fresh,
                               cells, hazard=hz, area_names=area_names())
        path = out_dir / f"test_{hz}.json"
        job.write(path, payload)
        print(f"  {hz}: replay of {day:%Y-%m-%d} ({col} mean {rows[col].mean():.1f}) -> {path}: "
              f"{preds.risk_category.value_counts().to_dict()}")
        paths.append(path)
    return paths


def step_baseline(exp: ExperimentConfig, start: date, end: date, hazard: str = "flood") -> pd.DataFrame:
    """Stage A rule baseline (§8): fit thresholds on train, score on development (§9.4).
    Writes the thresholds to artifacts/ and a short report to reports/."""
    import json

    from ground.evaluation import metrics
    from ground.ingest.audit import md_table
    from ground.models import baseline

    df = model_frame(exp, start, end, hazard)
    for name, part in df.groupby("split"):
        print(f"baseline ({hazard}) {name}: {metrics.counts(part.label)}")
    train = df[df.split == "train"]
    try:
        model = baseline.fit(train, hazard, exp.raw.get("baseline", {}).get("objective", "f1"))
    except ValueError as e:
        raise SystemExit(f"baseline ({hazard}): {e}. Collect evidence first (Milestone 0-2).")
    problems = checks.fit_cutoff(train[train.label.notna()], hazard_splits(exp, hazard), f"{hazard} baseline")
    if problems:
        raise checks.LeakageError("; ".join(problems))

    dev = df[df.split == "development"]
    rep = baseline.evaluate(model, dev, exp.raw["evaluation"].get("rainy_window_mm"))
    art = ROOT.parent / "artifacts" / f"baseline_{hazard}_{FEATURE_VERSION}.json"
    art.parent.mkdir(parents=True, exist_ok=True)
    art.write_text(json.dumps({**model.to_dict(), "feature_version": FEATURE_VERSION,
                               "protocol_version": exp.protocol_version}, indent=2, default=str))
    out = REPORTS / f"baseline_{hazard}.md"
    lines = [f"# Rule baseline: {hazard}", "",
             f"Thresholds chosen on {model.fit_rows} known training windows ({model.fit_positives} positive) "
             f"by {model.objective}: " + ", ".join(f"`{k}` >= {v:.3g}" for k, v in model.thresholds.items()) + ".",
             "Scored on the development season. Metrics count agreement with the available labels, "
             "not real-world detection; unknown labels are excluded and counted.", "",
             md_table(rep)]
    out.write_text("\n".join(lines) + "\n", encoding="utf8")
    print(rep.to_string(index=False))
    print(f"  thresholds -> {art}; report -> {out}")
    return rep


def summarise(df: pd.DataFrame, out: Path) -> None:
    complete = df.miss_fc_hours == 0
    print(f"features: {df.cell_id.nunique()} cells x {df.issue_time.nunique()} issue times = {len(df):,} rows -> {out}")
    print(f"  complete windows: {complete.mean():.1%}; splits: {df.split.value_counts(dropna=False).to_dict()}")
    print(f"  lead offsets used (max per window): {df.fc_max_lead_offset_days.value_counts().sort_index().to_dict()}")
    q = df.wx_fc_rain_window_sum.quantile([0.5, 0.9, 0.99]).round(1).to_dict()
    print(f"  window rain (mean of models), mm: median {q[0.5]}, p90 {q[0.9]}, p99 {q[0.99]}, max {df.wx_fc_rain_window_sum.max():.1f}")
    per_day = df.groupby("issue_time").wx_fc_rain_window_sum.agg(["min", "max"])
    print(f"  within-day spread across cells: median {(per_day['max'] - per_day['min']).median():.2f} mm")
    if "wx_fc_twb_max_window" in df:
        tw = df.wx_fc_twb_max_window
        print(f"  forecast wet-bulb max, °C: median {tw.median():.1f}, p99 {tw.quantile(0.99):.1f}, max {tw.max():.1f}; "
              f"complete heat windows {(df.miss_heat_hours == 0).mean():.1%}")


AREA_NAMES = CONFIGS / "area_names.csv"


def area_names() -> Dict[str, str]:
    """cell_id -> human area name (D-037); empty until `pipeline area-names` has been run."""
    from ground.ingest import areas
    return areas.load(AREA_NAMES)


def step_area_names(exp: ExperimentConfig, offline: bool = False) -> Path:
    """Name every cell after its nearest OpenStreetMap neighbourhood point (D-037) -> configs/area_names.csv."""
    from ground.ingest import areas, osm

    cells = pd.read_parquet(CELLS)
    b = 0.02                                   # wide enough to catch neighbourhood points just outside the grid
    bbox = (cells.centroid_lat.min() - b, cells.centroid_lon.min() - b, cells.centroid_lat.max() + b, cells.centroid_lon.max() + b)
    els = osm.elements(osm.fetch(areas.query(bbox), DATA / "raw" / "osm", DATA / "raw" / "manifest.jsonl", offline))
    table = areas.name_cells(cells, areas.places(els))
    table.to_csv(AREA_NAMES, index=False)
    far = (table.distance_km > 1.5).sum()
    print(f"area names: {table.area_name.nunique()} names for {len(table)} cells from {table.place.nunique()} OSM places "
          f"({far} cells more than 1.5 km from a place point) -> {AREA_NAMES}")
    return AREA_NAMES


def gazetteer_path() -> Path:
    return DATA / "interim" / "gazetteer.parquet"


def step_gazetteer(exp: ExperimentConfig, offline: bool = False) -> pd.DataFrame:
    """Named streets, stops, landmarks and neighbourhoods in the pilot, from OSM (for evidence locations)."""
    from ground.ingest import osm, places

    path = gazetteer_path()
    if path.exists():
        return pd.read_parquet(path)
    snap = date.fromisoformat(str(exp.raw["built"]["snapshot_date"]))
    els = osm_elements(exp, snap, offline)
    cells = pd.read_parquet(CELLS)
    b = float(exp.raw["built"]["bbox_buffer_deg"])
    bbox = (cells.centroid_lat.min() - b, cells.centroid_lon.min() - b,
            cells.centroid_lat.max() + b, cells.centroid_lon.max() + b)
    try:
        pois = osm.elements(osm.fetch(places.query(snap, bbox), DATA / "raw" / "osm", DATA / "raw" / "manifest.jsonl",
                                      offline, waits=(30, 60)))
        complete = True
    except (RuntimeError, SystemExit) as e:
        print(f"  neighbourhoods, bus stops and landmarks not available ({e}); streets only for now")
        pois, complete = [], False
    g = places.gazetteer(els["roads"], pois, cells.cell_id.tolist(), exp.h3_resolution)
    if complete:                       # a streets-only gazetteer is rebuilt next time, when Overpass may answer
        path.parent.mkdir(parents=True, exist_ok=True)
        g.to_parquet(path, index=False)
    print(f"gazetteer: {len(g):,} entries ({g.kind.value_counts().to_dict()}) -> {path}")
    return g


def step_place(exp: ExperimentConfig, name: str, near: Optional[str]) -> None:
    """Print candidate coordinates for a place named in a flood report."""
    from ground.ingest import places

    g = step_gazetteer(exp)
    hits = places.lookup(g, name, near)
    if hits.empty:
        print(f"no match for {name!r} in the pilot area. Try a shorter or different spelling, or place it "
              "by hand on a map (and check it is inside the pilot grid).")
        return
    cols = ["name", "kind", "precision", "lat", "lon", "cell_id", "score"] + (["near_km"] if "near_km" in hits else [])
    out = hits[cols].assign(lat=hits.lat.round(5), lon=hits.lon.round(5), score=hits.score.round(2))
    print(out.to_string(index=False))
    if (hits.kind == "street").sum() > 1 and not near:
        print("\nThis street crosses several cells. Add --near \"<bus stop, junction or area in the report>\" "
              "to pick the stretch, or record the point as `district` if the report doesn't say where.")


def step_evidence_leads(exp: ExperimentConfig, start: date, end: date, n: int) -> Path:
    """Checklist of the rainiest training windows to search for flood reports."""
    from ground.ingest import evidence

    labels = load_labels_covering(exp, start, end)
    from ground.ingest import social

    out = evidence.leads(labels[labels.split == "train"], n)
    # X's own search page takes dates for free; until: is exclusive, so it runs to the day after the window ends.
    day = pd.to_datetime(out.search_dates.str.split(", ").str[0], format="%d %b %Y")
    out.insert(out.columns.get_loc("news_search") + 1, "x_search",
               [social.x_web_search(exp.raw["social"]["place_names"][:12], f"{d:%Y-%m-%d}",
                                    f"{d + pd.Timedelta(days=2):%Y-%m-%d}") for d in day])
    path = DATA / "review" / "evidence_leads.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False)
    print(f"{len(out)} windows to search (training period, wettest first) -> {path}")
    print(out[["window_lagos", "pilot_mean_mm", "wettest_cell_mm"]].head(10).to_string(index=False))
    return path


def social_paths() -> Dict[str, Path]:
    d = DATA / "interim" / "social"
    return {"x": d / "posts_x.parquet", "threads": d / "posts_threads.parquet", "manual": d / "posts_manual.parquet"}


def step_social_search(exp: ExperimentConfig, platform: str, start: date, end: date, n: int) -> None:
    """Search X or Threads in the wettest training windows (the evidence leads) for flood posts."""
    from ground.evaluation.splits import bounds
    from ground.ingest import evidence, imerg, social

    cfg = exp.raw["social"]
    env = imerg.read_dotenv(ROOT.parent / ".env")
    var = {"x": "X_BEARER_TOKEN", "threads": "THREADS_ACCESS_TOKEN"}[platform]
    token = os.environ.get(var) or env.get(var)
    if not token:
        raise SystemExit(f"no {var} in the environment or ground/.env. Without API access, collect posts by hand "
                         "with the x_search links in evidence_leads.csv and load them with social-import.")
    t0, t1 = bounds(exp.splits.train)                   # never the hold-out
    labels = load_labels_covering(exp, start, end)
    leads = evidence.leads(labels[labels.split == "train"], n)
    rain = labels[labels.split == "train"].groupby("window_start").observed_rain_mm.mean().sort_values(ascending=False)
    wins = [pd.Timestamp(w) for w in rain.index[:len(leads)]]
    after = pd.Timedelta(hours=float(cfg["search_hours_after_window"]))
    cache = social.Cache(DATA / "raw" / "social", DATA / "raw" / "manifest.jsonl")
    posts = []
    for w in wins:
        a, b = max(w, t0), min(w + pd.Timedelta(hours=exp.window_hours) + after, t1)
        if a >= b:
            continue
        if platform == "x":
            for q in social.x_queries(cfg["place_names"]):
                posts += social.search_x(token, q, a, b, cache, int(cfg["max_pages_per_query"]))
        else:
            for name in cfg["threads_place_names"]:
                posts += social.search_threads(token, f"{name} flood", a, b, cache, int(cfg["max_pages_per_query"]))
        print(f"  {w.tz_convert('Africa/Lagos'):%d %b %Y}: {len(posts)} posts so far")
    allp = social.save_posts(posts, social_paths()[platform])
    print(f"{platform}: {len(posts)} posts from {len(wins)} windows ({len(allp)} stored) -> run social-candidates")


def step_social_import(path: Path) -> None:
    """Load posts copied by hand (url, created_at, text)."""
    from ground.ingest import social

    posts, problems = social.read_manual(path)
    for p in problems:
        print("FIX:", p)
    allp = social.save_posts(posts, social_paths()["manual"])
    print(f"{len(posts)} posts read, {len(problems)} problems ({len(allp)} manual posts stored) -> run social-candidates")


def candidates_path() -> Path:
    return DATA / "review" / "social_candidates.csv"


def step_social_candidates(exp: ExperimentConfig) -> Path:
    """Turn stored posts into candidate evidence rows for review. Keeps earlier accept/reject marks."""
    from ground.evaluation.splits import bounds
    from ground.ingest import social

    posts = [p for path in social_paths().values() for p in social.load_posts(path)]
    if not posts:
        raise SystemExit("no posts stored yet: run social-search or social-import first")
    g = step_gazetteer(exp)
    cand = social.candidates(posts, g, bounds(exp.splits.train))
    path = candidates_path()
    if path.exists():
        old = pd.read_csv(path, dtype=str).fillna("")
        marks = {(r.platform, r.post_id): r.accept for r in old.itertuples() if r.accept}
        cand["accept"] = [marks.get((r.platform, str(r.post_id)), "") for r in cand.itertuples()]
    path.parent.mkdir(parents=True, exist_ok=True)
    cand.to_csv(path, index=False)
    print(f"{len(posts)} posts -> {len(cand)} candidates mentioning flooding and a pilot place -> {path}")
    print("Open it, check each post (link, place, time, severity), write yes or no in `accept`, then run social-accept.")
    return path


def step_social_accept(exp: ExperimentConfig) -> None:
    """Copy accepted candidates into the evidence sheets, without the post text, and check them."""
    from ground.ingest import social

    path = candidates_path()
    if not path.exists():
        raise SystemExit("no social_candidates.csv: run social-candidates first")
    rows, problems = social.accepted(pd.read_csv(path, dtype=str))
    for p in problems:
        print("FIX:", p)
    out = DATA / "raw" / "evidence" / "social_accepted.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    rows.to_csv(out, index=False)
    print(f"{len(rows)} accepted rows -> {out}")
    step_evidence()


def step_threads_token(action: str) -> None:
    """check | refresh | exchange the Threads token in ground/.env (the token is never printed)."""
    from ground.ingest import imerg, social

    envp = ROOT.parent / ".env"
    env = imerg.read_dotenv(envp)
    token = os.environ.get("THREADS_ACCESS_TOKEN") or env.get("THREADS_ACCESS_TOKEN")
    app_id, redirect = env.get("THREADS_APP_ID"), env.get("THREADS_REDIRECT_URI")
    if action == "login-url":
        if not (app_id and redirect):
            raise SystemExit("put THREADS_APP_ID and THREADS_REDIRECT_URI (the exact Redirect Callback URL saved "
                             "in the app's Threads settings) in ground/.env first")
        print("Open this link while signed in to Threads, press Allow, then copy the whole address the browser "
              "lands on into ground/.env as THREADS_AUTH_CODE=<address> and run: threads-token code")
        print(social.threads_login_url(app_id, redirect))
        return
    if action == "code":
        raw, secret = env.get("THREADS_AUTH_CODE"), env.get("THREADS_APP_SECRET")
        if not (raw and secret and app_id and redirect):
            raise SystemExit("need THREADS_AUTH_CODE, THREADS_APP_ID, THREADS_APP_SECRET and THREADS_REDIRECT_URI "
                             "in ground/.env (run threads-token login-url first)")
        short = social.threads_code_token(app_id, secret, redirect, social.threads_code_from(raw))
        social.set_dotenv(envp, "THREADS_AUTH_CODE", "")             # one-time code: never reused
        tok, secs = social.threads_exchange(short, secret)
        social.set_dotenv(envp, "THREADS_ACCESS_TOKEN", tok)
        print(f"long-lived token saved to ground/.env; it expires in {secs / 86400:.0f} days (refresh before then)")
        return
    if action == "exchange":
        short, secret = env.get("THREADS_SHORT_TOKEN"), env.get("THREADS_APP_SECRET")
        if not (short and secret):
            raise SystemExit("put THREADS_SHORT_TOKEN (from the Graph API Explorer, valid 1 h) and THREADS_APP_SECRET "
                             "(App settings > Basic) in ground/.env first")
        tok, secs = social.threads_exchange(short, secret)
        social.set_dotenv(envp, "THREADS_ACCESS_TOKEN", tok)
        social.set_dotenv(envp, "THREADS_SHORT_TOKEN", "")
        print(f"long-lived token saved to ground/.env; it expires in {secs / 86400:.0f} days (refresh before then)")
        return
    if not token:
        raise SystemExit("no THREADS_ACCESS_TOKEN in ground/.env (use threads-token exchange first)")
    if action == "refresh":
        tok, secs = social.threads_refresh(token)
        social.set_dotenv(envp, "THREADS_ACCESS_TOKEN", tok)
        print(f"token refreshed and saved; it expires in {secs / 86400:.0f} days")
        return
    c = social.threads_check(token)
    if not c["valid"]:
        raise SystemExit(f"token refused: {c['error']}")
    if not c["search"]:
        raise SystemExit("token is valid but keyword search was refused (the app needs threads_keyword_search): "
                         + c["error"])
    print(f"token valid; a test search returned {c['results']} posts, {c['public_results']} of them from other accounts")
    if c["public_results"] == 0:
        print("Only your own posts (or none) came back: until Meta's App Review approves threads_keyword_search, "
              "search covers only the token owner's posts.")
    else:
        print("Public posts are searchable: social-search --platform threads is ready.")


def web_leads_path() -> Path:
    return DATA / "review" / "web_leads.csv"


def step_web_search(exp: ExperimentConfig, start: date, end: date, pages: Optional[int] = None) -> Path:
    """Collect news, agency and Nairaland leads for a person to check (D-023). Never a label."""
    from ground.evaluation.splits import bounds
    from ground.ingest import web

    if not CELLS.exists():
        raise SystemExit("no cells: run the grid step first")
    t0, t1 = bounds(exp.splits.train)                    # never the hold-out
    lo = max(t0, pd.Timestamp(start).tz_localize("UTC"))
    hi = min(t1, pd.Timestamp(end).tz_localize("UTC") + pd.Timedelta(days=1))
    if lo >= hi:
        raise SystemExit(f"web-search stays inside the training period "
                         f"({t0:%Y-%m-%d}..{(t1 - pd.Timedelta(days=1)):%Y-%m-%d}); "
                         "hold-out evidence waits for the frozen protocol")
    g = step_gazetteer(exp)
    cache = web.Cache(DATA / "raw" / "web", DATA / "raw" / "manifest.jsonl")
    items = web.collect(exp.raw["social"]["place_names"], lo, hi, cache, exp.raw.get("web", {}), pages)
    df = web.candidates(items, g, (lo, hi))
    path = web_leads_path()
    df = web.preserve_marks(df, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    print(f"web-search: {len(items):,} items -> {len(df):,} leads -> {path}")
    print("Open each link, check place/time/severity, write yes or no in `accept`, then run web-accept.")
    return path


def step_web_accept() -> None:
    """Copy accepted web leads into the evidence sheets, without the snippet, and check them."""
    from ground.ingest import social

    path = web_leads_path()
    if not path.exists():
        raise SystemExit("no web_leads.csv: run web-search first")
    rows, problems = social.accepted(pd.read_csv(path, dtype=str).fillna(""))
    for p in problems:
        print("FIX:", p)
    out = DATA / "raw" / "evidence" / "web_accepted.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    rows.to_csv(out, index=False)
    print(f"{len(rows)} accepted web leads -> {out}")
    step_evidence()


def step_evidence() -> None:
    sheets = sorted((DATA / "raw" / "evidence").glob("*.csv"))
    if not sheets:
        raise SystemExit("no sheets in ml/data/raw/evidence/ (copy ml/data_templates/evidence_template.csv)")
    from ground.ingest import evidence

    evidence.main([str(p) for p in sheets])


def step_outlook(exp: ExperimentConfig, model_name: "str | None" = None, now: "pd.Timestamp | None" = None,
                 live_payload=None) -> Path:
    """Two-week outlook (D-033): the trained models applied to the latest live forecast for each of the
    next `outlook.days` windows. Writes one JSON file for the API (import-outlook) and latest.json."""
    import json
    import joblib

    from ground.features import table as tbl
    from ground.ingest import manifest, rainfall_obs
    from ground.predict import outlook as ol
    from ground.predict import run as job

    ocfg, pcfg = exp.raw["outlook"], exp.raw["predict"]
    model_name = model_name or pcfg["model"]
    now = (now or pd.Timestamp.now(tz="UTC")).floor("min")
    cells = pd.read_parquet(CELLS)
    cell_ids = list(cells.cell_id)
    models_cfg = list(exp.raw["forecast"]["models"])
    variables = list(exp.raw["forecast"]["variables"])

    art_dir = ROOT.parent / "artifacts"
    hz_models = {}
    for hz in pcfg.get("hazards", ["flood"]):
        art = art_dir / f"{model_name}_{hz}_all_{FEATURE_VERSION}.joblib"
        if not art.exists():
            raise SystemExit(f"no {art.name}: train the {hz} {model_name} model first")
        conf = art_dir / f"conformal_{model_name}_{hz}_{FEATURE_VERSION}.joblib"
        hz_models[hz] = (art, joblib.load(art), joblib.load(conf) if conf.exists() else None)

    notes = []
    if live_payload is None:
        params = ol.live_params(cells.centroid_lat, cells.centroid_lon, variables, models_cfg,
                                ocfg["forecast_days"], ocfg["past_days"])
        resp = openmeteo._get_with_backoff(params, ol.LIVE_URL)
        live_payload = resp.json()
        raw = DATA / "raw" / "outlook" / f"forecast_{now:%Y%m%dT%H%M}.json"
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(resp.content)
        manifest.append(DATA / "raw" / "manifest.jsonl", manifest.ManifestRecord(
            provider="open-meteo-forecast", query=resp.url, retrieved_at=now.isoformat(), licence=openmeteo.LICENCE,
            checksum_sha256=manifest.sha256_bytes(resp.content), processing_version="outlook-v1", path=str(raw)))
    fc = ol.parse_live(live_payload, cell_ids, variables, models_cfg)

    product = exp.feature_rain_product
    obs = None
    try:
        step_rainfall(exp, (now - pd.Timedelta(days=4)).date(), now.date(), product)
        obs = load_rainfall(exp, product, now - pd.Timedelta(days=5), now)
    except (SystemExit, Exception) as e:                    # forecast fills the antecedent hours instead
        notes.append(f"antecedent rain from the forecast only ({product} unavailable: {str(e)[:120]})")
    latency = rainfall_obs.feature_latency(product)

    mt = sorted((DATA / "processed").glob(f"model_table_{FEATURE_VERSION}_*.parquet"))
    if not mt:
        raise SystemExit("no model table: run the table step first")
    hist = pd.read_parquet(mt[-1])
    static_cols = [f.name for f in tbl.SPEC if f.group in ("phy", "built")]
    static = hist.sort_values("issue_time").groupby("cell_id")[static_cols].last().reset_index()
    age = float(hist.loc[hist.split == "train", "src_age_hours"].median())
    notes.append(f"src_age_hours set to the training median ({age:.1f} h)")

    bands = {k: int(v) for k, v in ocfg["confidence"].items()}
    rows_all, days = [], []
    for k, start in enumerate(ol.window_starts(now, int(ocfg["days"]), exp.issue_hour_utc), 1):
        wr = ol.window_rows(fc, start, now, exp.window_hours)
        wx = window_features(wr, cell_ids, exp.window_hours)
        ht = heat_window_features(wr, cell_ids, exp.window_hours)
        an = ol.antecedent(fc, obs, start, cell_ids, latency, exp.antecedent_hours)
        r = wx.merge(ht, on="cell_id").merge(an, on="cell_id").merge(static, on="cell_id")
        r["issue_time"] = start
        r["src_age_hours"] = age
        r["day"] = k
        rows_all.append(r)
        lead = ol.lead_days(now, start)
        used = sorted(wr.model.unique())
        days.append({"day": k, "date": (start + pd.Timedelta(hours=1)).date().isoformat(),
                     "window_start": start.isoformat(), "window_end": (start + pd.Timedelta(hours=exp.window_hours)).isoformat(),
                     "lead_days": lead, "confidence": ol.confidence(lead, bands), "models": used})
    rows = pd.concat(rows_all, ignore_index=True)

    levels, versions = [], {}
    inf = float("inf")
    for hz, (art, model, bundle) in hz_models.items():
        feats = list(getattr(model, "features", None) or model.lgbm.features)
        req = job.required_sources(feats)
        fresh = {s: job.Freshness(0.0, inf, s in req) for s in ("forecast", "imerg-early")}
        preds = job.predict_day(rows, model, bundle, fresh)
        out = pd.concat([rows[["cell_id", "day"]], preds[["probability", "risk_category"]]], axis=1)
        out["hazard"] = hz
        out["level"] = [ol.level(c, p, ocfg["amber_probability"], ocfg["red_probability"])
                        for c, p in zip(out.risk_category, out.probability)]
        levels.append(out)
        versions[hz] = job.model_version(art, model_name, FEATURE_VERSION)
    levels = pd.concat(levels, ignore_index=True)

    payload = ol.payload(now, days, levels, cells, versions, FEATURE_VERSION, exp.grid_version, notes, area_names())
    out_dir = ROOT.parent / ocfg["output_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"outlook_{now:%Y%m%dT%H%M}.json"
    for p in (path, out_dir / "latest.json"):
        p.write_text(json.dumps(payload, indent=1, default=str), encoding="utf8")

    print(f"outlook issued {now:%Y-%m-%d %H:%M} UTC; {len(days)} days x {len(cell_ids)} cells x {len(hz_models)} hazards")
    for n in notes:
        print("  note:", n)
    tab = levels.pivot_table(index="day", columns=["hazard", "level"], values="cell_id", aggfunc="count", fill_value=0)
    d = pd.DataFrame(days).set_index("day")[["date", "confidence", "models"]]
    print(d.join(tab.set_axis([f"{a}:{b}" for a, b in tab.columns], axis=1)).to_string())
    print(f"  -> {path}\n  load: cd backend/Ground.Api && dotnet run -- import-outlook {path}")
    return path


def step_advisor_train(threshold: float = 0.3) -> dict:
    """Train the advisor's intent model (D-032) on configs/advisor/questions.csv, score it on the
    separate questions_test.csv and write configs/advisor/intent_model.json for the API."""
    from ground.advisor import intents as it
    adv = CONFIGS / "advisor"
    qs = it.read_questions(adv / "questions.csv")
    test = it.read_questions(adv / "questions_test.csv")
    ans = it.answers(adv)
    problems = it.check_coverage(qs, ans)
    if problems:
        raise SystemExit("advisor answers are incomplete:\n  " + "\n  ".join(problems))
    overlap = {q for _, _, q in qs} & {q for _, _, q in test}
    if overlap:
        raise SystemExit(f"test questions also appear in training: {sorted(overlap)[:5]}")
    vec, clf, C, cv = it.train(qs, threshold=threshold)
    classes = list(clf.classes_)
    P = clf.predict_proba(vec.transform([q for _, _, q in test]))
    ts = it.scores(P, classes, [i for i, _, _ in test], threshold)
    model = it.export(vec, clf, C, threshold, adv / "intent_model.json", [q for _, _, q in test[:12]])

    def by_lang(rows, sc):
        out = []
        for lang in it.LANGS:
            idx = [k for k, r in enumerate(rows) if r[1] == lang]
            if idx:
                ok = sum(sc["pred"][k] == rows[k][0] for k in idx)
                out.append(f"| {lang} | {len(idx)} | {ok / len(idx):.2f} |")
        return out
    cvb = cv[C]
    lines = [f"# Advisor intent model ({it.MODEL_VERSION}, D-032)", "",
             f"Trained {model['trained_at']} on {len(qs)} questions ({len(classes)} intents, "
             f"{len(vec.vocab)} features). C = {C} chosen by 5-fold stratified cross-validation.",
             f"A question is answered only when the best intent has probability ≥ {threshold}; otherwise the API "
             "falls back to passage search.", "",
             "## Cross-validation (training questions)", "", "| C | accuracy | answered | accuracy when answered |", "|---|---|---|---|"]
    lines += [f"| {c} | {cv[c]['accuracy']:.3f} | {cv[c]['answered']:.3f} | {cv[c]['accuracy_when_answered']:.3f} |" for c in cv]
    lines += ["", f"## Separate test questions (never used in training): {ts['n']}", "",
              f"Accuracy {ts['accuracy']:.3f}; answered {ts['answered']:.3f}; accuracy when answered "
              f"{ts['accuracy_when_answered']:.3f}.", "", "| language | questions | accuracy |", "|---|---|---|"]
    lines += by_lang(test, ts)
    wrong = [(r, ts["pred"][k], ts["top"][k]) for k, r in enumerate(test) if ts["pred"][k] != r[0]]
    lines += ["", "### Test mistakes", ""]
    lines += [f"- [{r[1]}] \"{r[2]}\": expected {r[0]}, got {p} ({t:.2f})" for r, p, t in wrong] or ["- none"]
    lines += ["", "Cross-validation folds share paraphrases written by the same people, so the separate test "
              "set is the fairer estimate. Both sets were written by the team, not collected from residents; "
              "real questions are likely to be harder."]
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "advisor_intents.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return {"C": C, "cv": cvb["accuracy"], "test": ts["accuracy"]}


def main(argv: "List[str] | None" = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["grid", "weather", "features", "terrain", "rainfall", "audit", "rebuild", "built", "heatobs", "table",
                                      "labels", "review-sample", "review-check", "baseline", "logreg", "lgbm", "graph", "gnn", "stack", "conformal", "explain", "dashboard-demo", "predict", "test-runs",
                                      "gazetteer", "place", "evidence", "evidence-leads",
                                      "social-search", "social-import", "social-candidates", "social-accept",
                                      "threads-token", "sar", "embeddings", "web-search", "web-accept", "advisor-train", "outlook",
                                      "area-names", "ablation", "holdout", "freeze", "al-sim", "advisor-panel", "advisor-panel-score"])
    ap.add_argument("--platform", choices=["x", "threads"], help="social-search: which API")
    ap.add_argument("--file", type=Path, help="social-import: CSV of posts copied by hand (url, created_at, text)")
    ap.add_argument("query", nargs="?", help="place: the place name as written in the report")
    ap.add_argument("--near", help="place: a second place from the report, to pick the stretch of a long street")
    ap.add_argument("--start", type=date.fromisoformat)
    ap.add_argument("--end", type=date.fromisoformat)
    ap.add_argument("--include-holdout", action="store_true")
    ap.add_argument("--url", default=os.environ.get("GROUND_API_URL", "https://ground-run-yaba.denmarkeast.cloudapp.azure.com/api"),
                    help="advisor-panel: API base URL")
    ap.add_argument("--rehearsal", action="store_true", help="holdout: run on the development season instead")
    ap.add_argument("--dem", help="DEM product for the terrain step (default: config dem_product)")
    ap.add_argument("--product", help="IMERG product for the rainfall step (default: config feature_product)")
    ap.add_argument("--date", type=date.fromisoformat, help="built: OSM snapshot date (default: config)")
    ap.add_argument("--model", default="stack", choices=["stack", "lgbm", "logreg", "gnn"],
                    help="conformal: which saved model to calibrate")
    ap.add_argument("--hazard", default="flood", choices=["flood", "heat"], help="baseline: which hazard")
    ap.add_argument("--n", type=int, default=300, help="review-sample: items to review (§6.5 aims for 300+)")
    ap.add_argument("--reviewers", nargs="+", help="review-sample: two reviewer codes (initials)")
    ap.add_argument("--seed", type=int, default=0, help="review-sample: random seed")
    ap.add_argument("--strategy", default="stratified", choices=["stratified", "uncertainty"],
                    help="review-sample: stratified (§6.5) or uncertainty (active learning, D-029)")
    ap.add_argument("--batch", help="review-check: batch folder name under data/review/")
    ap.add_argument("--offline", action="store_true", help="rebuild: use stored inputs only, never download")
    ap.add_argument("--no-checksums", action="store_true", help="audit: skip re-hashing downloaded files")
    ap.add_argument("--workers", type=int, default=4, help="parallel downloads for the rainfall step")
    ap.add_argument("--years", type=int, nargs="+", help="embeddings: layer years (default: config)")
    ap.add_argument("--pages", type=int, help="web-search: Nairaland result pages per place (default: config)")
    args = ap.parse_args(argv)
    exp = load_experiment(CONFIGS / "experiment.yaml")

    if args.step == "gazetteer":
        step_gazetteer(exp, args.offline)
        return
    if args.step == "place":
        if not args.query:
            ap.error('give the place name, e.g. place "Herbert Macaulay Way"')
        step_place(exp, args.query, args.near)
        return
    if args.step == "social-import":
        if not args.file:
            ap.error("--file is required")
        step_social_import(args.file)
        return
    if args.step == "threads-token":
        if (args.query or "check") not in ("check", "refresh", "exchange", "login-url", "code"):
            ap.error("threads-token takes check, refresh, exchange, login-url or code")
        step_threads_token(args.query or "check")
        return
    if args.step == "social-candidates":
        step_social_candidates(exp)
        return
    if args.step == "social-accept":
        step_social_accept(exp)
        return
    if args.step == "web-accept":
        step_web_accept()
        return
    if args.step == "evidence":
        step_evidence()
        return
    if args.step == "grid":
        step_grid(exp)
        return
    if args.step == "terrain":
        step_terrain(exp, args.dem)
        return
    if args.step == "built":
        step_built(exp, args.date)
        return
    if args.step == "graph":
        step_graph(exp)
        return
    if args.step == "review-check":
        if not args.batch:
            ap.error("--batch is required")
        step_review_check(exp, args.batch)
        return
    if args.step == "rebuild":
        step_rebuild(exp, args.offline, not args.no_checksums)
        return
    if args.step == "audit":
        step_audit(exp, not args.no_checksums)
        return
    if args.step == "outlook":
        step_outlook(exp, args.model if args.model != "stack" else None)
        return
    if args.step == "area-names":
        step_area_names(exp, args.offline)
        return
    if args.step == "advisor-train":
        step_advisor_train()
        return
    if args.step == "advisor-panel":
        step_advisor_panel(args.url, args.reviewers or [])
        return
    if args.step == "advisor-panel-score":
        step_advisor_panel_score()
        return
    if args.step == "freeze":
        step_freeze(exp)
        return
    if args.step == "embeddings":                     # static yearly layers: no dates needed
        step_embeddings(exp, args.years)
        return
    if not (args.start and args.end) or args.end < args.start:
        ap.error("--start and --end are required, with end >= start")
    if args.step == "weather":
        step_weather(exp, args.start, args.end)
    elif args.step == "predict":
        step_predict(exp, args.date or args.start, args.model if args.model != "stack" else None, args.include_holdout)
    elif args.step == "dashboard-demo":
        step_dashboard_demo(exp, args.start, args.end)
    elif args.step == "explain":
        step_explain(exp, args.start, args.end, args.hazard, args.model)
    elif args.step == "conformal":
        step_conformal(exp, args.start, args.end, args.hazard, args.model)
    elif args.step == "stack":
        step_stack(exp, args.start, args.end, args.hazard)
    elif args.step == "gnn":
        step_gnn(exp, args.start, args.end, args.hazard)
    elif args.step == "lgbm":
        step_lgbm(exp, args.start, args.end, args.hazard)
    elif args.step == "holdout":
        step_holdout(exp, args.start, args.end, rehearsal=args.rehearsal)
    elif args.step == "al-sim":
        step_al_sim(exp, args.start, args.end, args.hazard)
    elif args.step == "ablation":
        step_ablation(exp, args.start, args.end, args.hazard)
    elif args.step == "logreg":
        step_logreg(exp, args.start, args.end, args.hazard)
    elif args.step == "baseline":
        step_baseline(exp, args.start, args.end, args.hazard)
    elif args.step == "social-search":
        if not args.platform:
            ap.error("--platform x or threads is required")
        step_social_search(exp, args.platform, args.start, args.end, args.n if args.n != 300 else 40)
    elif args.step == "evidence-leads":
        step_evidence_leads(exp, args.start, args.end, args.n if args.n != 300 else 40)
    elif args.step == "test-runs":
        step_test_runs(exp, args.start, args.end)
    elif args.step == "web-search":
        step_web_search(exp, args.start, args.end, args.pages)
    elif args.step == "labels":
        if args.hazard == "heat":
            step_heat_labels(exp, args.start, args.end)
        else:
            step_labels(exp, args.start, args.end)
    elif args.step == "review-sample":
        step_review_sample(exp, args.start, args.end, args.n, args.reviewers or [], args.seed, args.strategy)
    elif args.step == "table":
        step_table(exp, args.start, args.end)
    elif args.step == "heatobs":
        step_heatobs(exp, args.start, args.end, include_holdout=args.include_holdout)
    elif args.step == "sar":
        step_sar(exp, args.start, args.end, args.include_holdout)
    elif args.step == "rainfall":
        step_rainfall(exp, args.start, args.end, args.product, args.include_holdout, args.workers)
    else:
        step_features(exp, args.start, args.end, args.include_holdout)


if __name__ == "__main__":
    main()
