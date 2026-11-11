"""Phase 1 pipeline, one step per command. Run from ml/:

  python -m ground.pipeline grid
  python -m ground.pipeline weather  --start 2024-06-01 --end 2024-06-30
  python -m ground.pipeline features --start 2024-06-01 --end 2024-06-30
  python -m ground.pipeline terrain  [--dem cop30]
  python -m ground.pipeline rainfall --start 2024-06-01 --end 2024-06-30 [--product imerg-final]
  python -m ground.pipeline built    [--date 2024-01-01]  OSM built environment (default: config snapshot)
  python -m ground.pipeline audit    [--no-checksums]     -> reports/data_audit.md
  python -m ground.pipeline rebuild  [--offline]          every step above, train + development only

Every step is idempotent: downloads are cached by query, outputs are overwritten, not appended.
"""
from __future__ import annotations

import argparse
import time
from datetime import date, timedelta
from pathlib import Path
from typing import List, Tuple

import pandas as pd

from ground.config import ExperimentConfig, load_experiment, load_study_area
from ground.evaluation import checks, splits
from ground.features import terrain
from ground.features.weather import window_features
from ground.ingest import dem, imerg, openmeteo
from ground.spatial import grid
from ground.timeutil import issue_times

ROOT = Path(__file__).resolve().parents[2]          # ml/
CONFIGS = ROOT.parent / "configs"
DATA = ROOT / "data"
CELLS = DATA / "processed" / "cells.parquet"
FEATURE_VERSION = "wx-v1"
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
        params = openmeteo.build_params(
            cells.centroid_lat, cells.centroid_lon, a, b,
            exp.forecast_variables, exp.forecast_models, exp.max_lead_offset_days,
        )
        if not openmeteo.is_cached(params, cache):
            if offline:
                raise SystemExit(f"offline: forecasts for {a}..{b} are not cached")
            if downloaded:
                time.sleep(pause_seconds)     # stay under Open-Meteo's per-minute limit
            downloaded = True
        payload, retrieved = openmeteo.fetch(params, cache, DATA / "raw" / "manifest.jsonl", PROCESSING_VERSION)
        rows = openmeteo.parse_response(
            payload, list(cells.cell_id), exp.forecast_variables, exp.forecast_models,
            exp.max_lead_offset_days, exp.publication_delay_hours, retrieved,
        )
        path = out_dir / f"{a:%Y%m%d}_{b:%Y%m%d}.parquet"
        rows.to_parquet(path, index=False)
        print(f"weather: {a}..{b}: {len(rows):,} values, {rows.value.isna().mean():.1%} null -> {path.name}")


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


def step_built(exp: ExperimentConfig, snapshot: "date | None" = None, offline: bool = False) -> pd.DataFrame:
    """Built-environment features from OSM as it was on `snapshot` (D-015)."""
    from ground.features import built
    from ground.ingest import osm

    bcfg = exp.raw["built"]
    snapshot = snapshot or date.fromisoformat(str(bcfg["snapshot_date"]))
    if snapshot >= exp.splits.holdout[0]:
        raise SystemExit(f"OSM snapshot {snapshot} is not before the hold-out ({exp.splits.holdout[0]}) (§5.2)")
    widths = {k: float(v) for k, v in bcfg["road_width_m"].items()}
    cells = pd.read_parquet(CELLS)
    b = float(bcfg["bbox_buffer_deg"])
    bbox = (cells.centroid_lat.min() - b, cells.centroid_lon.min() - b,
            cells.centroid_lat.max() + b, cells.centroid_lon.max() + b)
    proj = built.Projection(float(cells.centroid_lat.mean()), float(cells.centroid_lon.mean()))
    cache, man = DATA / "raw" / "osm", DATA / "raw" / "manifest.jsonl"

    n = int(bcfg.get("tiles_per_side", 4))
    got = []
    for k, tb in enumerate(osm.tiles(bbox, n), 1):
        got += osm.elements(osm.fetch(osm.query(snapshot, tb, list(widths)), cache, man, offline))
        print(f"  tile {k}/{n * n}", flush=True)
    els = osm.split(osm.unique(got), list(widths))
    print("built: OSM on " + f"{snapshot}: " + ", ".join(f"{len(v):,} {k}" for k, v in els.items()))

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


def step_rainfall(exp: ExperimentConfig, start: date, end: date, product: "str | None" = None,
                  include_holdout: bool = False, workers: int = 8) -> pd.DataFrame:
    """Observed IMERG rain for windows issued in [start, end] (D-014).

    Fetches from 4 days before start (72 h antecedent window + latency) to the day after end (the
    last 24 h window). Label products (Final) are label evidence: hold-out days need the unlock."""
    product = product or exp.feature_rain_product
    if product not in imerg.DATASETS:
        raise SystemExit(f"unknown product {product!r}; use one of {sorted(imerg.DATASETS)}")
    lo, hi = start - timedelta(days=4), end + timedelta(days=1)
    if product == exp.raw["rainfall_obs"]["label_product"]:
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
    frames = []
    for a, b in months(lo, hi):
        recs = [imerg.fetch_day(client, product, d, slab, cache, man, workers) for d in imerg.days(a, b)]
        parts = [imerg.day_to_rows(r) for r in recs]
        px = pd.concat([p for p in parts if len(p)] or parts[:1], ignore_index=True)
        rows = imerg.to_cells(px, pixels)
        rows.to_parquet(out_dir / f"{a:%Y%m%d}_{b:%Y%m%d}.parquet", index=False)
        listed = sum(len(r["files"]) for r in recs)
        missing = sum(f["status"] != "ok" for r in recs for f in r["files"])
        expected = 48 * len(recs)
        rain = px.groupby(px.obs_start.dt.floor("D")).rain_mm.mean()
        print(f"  {a}..{b}: {listed}/{expected} files listed, {missing} missing; "
              f"daily rain (pixel mean) median {rain.median():.1f} mm, max {rain.max():.1f} mm")
        frames.append(rows)
    return pd.concat(frames, ignore_index=True)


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

    stage(f"features {start}..{end}")
    step_features(exp, start, end)
    done.append("features")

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
    rows = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    rows = rows[(rows.valid_time >= start) & (rows.valid_time < end)]
    # Overlapping downloads of the same value are identical; keep one.
    return rows.drop_duplicates(["cell_id", "model", "variable", "valid_time", "lead_offset_days"])


def step_features(exp: ExperimentConfig, start: date, end: date, include_holdout: bool = False) -> pd.DataFrame:
    cells = pd.read_parquet(CELLS)
    issues = issue_times(start, end, exp.issue_hour_utc)
    rows = load_weather(exp, issues[0], issues[-1] + pd.Timedelta(hours=exp.window_hours))

    snaps = []
    for t in issues:
        sel = openmeteo.select_for_window(rows, t, exp.window_hours)
        f = window_features(sel, cells.cell_id, exp.window_hours, exp.forecast_models)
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


def summarise(df: pd.DataFrame, out: Path) -> None:
    complete = df.miss_fc_hours == 0
    print(f"features: {df.cell_id.nunique()} cells x {df.issue_time.nunique()} issue times = {len(df):,} rows -> {out}")
    print(f"  complete windows: {complete.mean():.1%}; splits: {df.split.value_counts(dropna=False).to_dict()}")
    print(f"  lead offsets used (max per window): {df.fc_max_lead_offset_days.value_counts().sort_index().to_dict()}")
    q = df.wx_fc_rain_window_sum.quantile([0.5, 0.9, 0.99]).round(1).to_dict()
    print(f"  window rain (mean of models), mm: median {q[0.5]}, p90 {q[0.9]}, p99 {q[0.99]}, max {df.wx_fc_rain_window_sum.max():.1f}")
    per_day = df.groupby("issue_time").wx_fc_rain_window_sum.agg(["min", "max"])
    print(f"  within-day spread across cells: median {(per_day['max'] - per_day['min']).median():.2f} mm")


def main(argv: "List[str] | None" = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["grid", "weather", "features", "terrain", "rainfall", "audit", "rebuild", "built"])
    ap.add_argument("--start", type=date.fromisoformat)
    ap.add_argument("--end", type=date.fromisoformat)
    ap.add_argument("--include-holdout", action="store_true")
    ap.add_argument("--dem", help="DEM product for the terrain step (default: config dem_product)")
    ap.add_argument("--product", help="IMERG product for the rainfall step (default: config feature_product)")
    ap.add_argument("--date", type=date.fromisoformat, help="built: OSM snapshot date (default: config)")
    ap.add_argument("--offline", action="store_true", help="rebuild: use stored inputs only, never download")
    ap.add_argument("--no-checksums", action="store_true", help="audit: skip re-hashing downloaded files")
    ap.add_argument("--workers", type=int, default=8, help="parallel downloads for the rainfall step")
    args = ap.parse_args(argv)
    exp = load_experiment(CONFIGS / "experiment.yaml")

    if args.step == "grid":
        step_grid(exp)
        return
    if args.step == "terrain":
        step_terrain(exp, args.dem)
        return
    if args.step == "built":
        step_built(exp, args.date)
        return
    if args.step == "rebuild":
        step_rebuild(exp, args.offline, not args.no_checksums)
        return
    if args.step == "audit":
        step_audit(exp, not args.no_checksums)
        return
    if not (args.start and args.end) or args.end < args.start:
        ap.error("--start and --end are required, with end >= start")
    if args.step == "weather":
        step_weather(exp, args.start, args.end)
    elif args.step == "rainfall":
        step_rainfall(exp, args.start, args.end, args.product, args.include_holdout, args.workers)
    else:
        step_features(exp, args.start, args.end, args.include_holdout)


if __name__ == "__main__":
    main()
