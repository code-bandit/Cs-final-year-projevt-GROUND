"""AlphaEarth Foundations annual satellite embeddings per cell (handbook C4, D-027).

Source: Google Satellite Embedding V1 (AlphaEarth Foundations), annual, 10 m, 64 bands, as open
Cloud-Optimised GeoTIFFs on Source Cooperative (CC BY 4.0; no account needed). Only the window over
the pilot is read, by HTTP range requests.

  python -m ground.pipeline embeddings --years 2023 2024 2025

Attribution (required): "The AlphaEarth Foundations Satellite Embedding dataset is produced by
Google and Google DeepMind."

Values are int8; -128 is no data. De-quantised value = (v / 127.5)^2 * sign(v) (dataset README).
Each pixel vector has unit length; a cell's embedding is the mean of its pixel vectors, scaled back
to unit length.

Y-1 rule (C4): a window issued in year Y may use the layer for year Y-1 or earlier, never Y (the
Y layer is built from that year's imagery, floods included). `layer_for` also takes publication
dates, so training and live inference can apply the same publication lag.
"""
from __future__ import annotations

from datetime import date
from typing import Dict, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

INDEX_URL = "https://data.source.coop/tge-labs/aef/v1/annual/aef_index.parquet"
S3_PREFIX = "s3://us-west-2.opendata.source.coop/"
HTTPS_PREFIX = "https://data.source.coop/"
LICENCE = "CC BY 4.0; The AlphaEarth Foundations Satellite Embedding dataset is produced by Google and Google DeepMind."
BANDS = 64
NODATA = -128
COLUMNS = [f"emb_{i:02d}" for i in range(BANDS)]


def https(path: str) -> str:
    return HTTPS_PREFIX + path[len(S3_PREFIX):] if path.startswith(S3_PREFIX) else path


def tiles(index: pd.DataFrame, lonlat_bounds: Tuple[float, float, float, float],
          years: Sequence[int]) -> pd.DataFrame:
    """Index rows whose WGS84 box fully contains the pilot box, one per year (the first if several)."""
    w, s, e, n = lonlat_bounds
    m = index[(index.wgs84_west <= w) & (index.wgs84_east >= e) & (index.wgs84_south <= s)
              & (index.wgs84_north >= n) & index.year.isin(list(years))]
    missing = sorted(set(years) - set(m.year))
    if missing:
        raise SystemExit(f"no single AlphaEarth tile covers the pilot for years {missing}")
    return m.sort_values(["year", "path"]).drop_duplicates("year").reset_index(drop=True)


def dequantise(raw: np.ndarray) -> np.ndarray:
    v = raw.astype("float32")
    out = (v / 127.5) ** 2 * np.sign(v)
    out[raw == NODATA] = np.nan
    return out


def cell_means(raw: np.ndarray, pix_cells: np.ndarray) -> pd.DataFrame:
    """raw: (64, h, w) int8; pix_cells: (h, w) cell ids. Mean unit vector per cell, renormalised,
    over pixels with data in all bands."""
    if raw.shape[0] != BANDS or raw.shape[1:] != pix_cells.shape:
        raise ValueError(f"expected ({BANDS}, h, w) matching the pixel grid, got {raw.shape}")
    vals = dequantise(raw).reshape(BANDS, -1).T
    cells = pix_cells.ravel()
    ok = (cells != "") & np.isfinite(vals).all(axis=1)
    df = pd.DataFrame(vals[ok], columns=COLUMNS)
    df.insert(0, "cell_id", cells[ok])
    g = df.groupby("cell_id")
    mean = g[COLUMNS].mean()
    norm = np.linalg.norm(mean.to_numpy(), axis=1, keepdims=True)
    mean.loc[:, COLUMNS] = mean.to_numpy() / np.where(norm > 0, norm, 1)
    mean.insert(0, "n_pixels", g.size())
    return mean.reset_index()


def layer_for(issue_time: pd.Timestamp, published: Mapping[int, date], lag_years: int = 1,
              require_published: bool = True) -> Optional[int]:
    """Latest layer year <= issue year - lag_years that was published by the issue time
    (when require_published). None when no layer qualifies."""
    t = pd.Timestamp(issue_time)
    t = t.tz_convert("UTC") if t.tzinfo else t.tz_localize("UTC")
    ok = [y for y, d in published.items() if y <= t.year - lag_years
          and (not require_published or (d is not None and pd.Timestamp(d, tz="UTC") <= t))]
    return max(ok) if ok else None


def attach(table: pd.DataFrame, emb: pd.DataFrame, published: Mapping[int, date], lag_years: int = 1,
           require_published: bool = True, n_components: int = 5,
           fit_years: Optional[Sequence[int]] = None) -> pd.DataFrame:
    """Add emb_year and emb_pc1..k to rows with cell_id and issue_time. Principal components are
    fitted on the layers in `fit_years` only (the ones training rows use), never on later layers.
    Rows with no allowed layer get NaN (counted as missing, never filled)."""
    years = {t: layer_for(t, published, lag_years, require_published) for t in table.issue_time.unique()}
    out = table.copy()
    out["emb_year"] = out.issue_time.map(years).astype("Int64")
    fit = emb[emb.year.isin(list(fit_years))] if fit_years is not None else emb
    if fit.empty:
        raise ValueError("no embedding layers to fit the components on")
    x = fit[COLUMNS].to_numpy()
    mu = x.mean(axis=0)
    _, _, vt = np.linalg.svd(x - mu, full_matrices=False)
    k = min(n_components, vt.shape[0])
    scores = (emb[COLUMNS].to_numpy() - mu) @ vt[:k].T
    pcs = pd.DataFrame(scores, columns=[f"emb_pc{i + 1}" for i in range(k)])
    pcs["cell_id"], pcs["emb_year"] = emb.cell_id.to_numpy(), emb.year.astype("Int64").to_numpy()
    return out.merge(pcs, on=["cell_id", "emb_year"], how="left")


def read_window(href: str, utm_bounds: Tuple[float, float, float, float]) -> Tuple[np.ndarray, object]:
    """The pilot window of one tile: (64, h, w) int8 and its affine transform. The tiles are stored
    bottom-up (positive y pixel size), so the window is computed from the transform directly."""
    import rasterio
    from affine import Affine
    from rasterio.windows import Window

    minx, miny, maxx, maxy = utm_bounds
    env = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tiff",
               GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2")
    with rasterio.Env(**env), rasterio.open("/vsicurl/" + href) as src:
        t = src.transform
        c0, c1 = sorted(((minx - t.c) / t.a, (maxx - t.c) / t.a))
        r0, r1 = sorted(((miny - t.f) / t.e, (maxy - t.f) / t.e))
        c0, r0 = int(np.floor(c0)), int(np.floor(r0))
        w, h = int(np.ceil(c1)) - c0, int(np.ceil(r1)) - r0
        raw = src.read(window=Window(c0, r0, w, h))
        return raw, Affine(t.a, t.b, t.c + c0 * t.a, t.d, t.e, t.f + r0 * t.e)


def published_dates(cfg: Mapping[object, object]) -> Dict[int, date]:
    return {int(y): (date.fromisoformat(str(d)) if d else None) for y, d in cfg.items()}
