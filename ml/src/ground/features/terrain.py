"""Static terrain features per cell (§7, D-013): HAND, TWI, slope, elevation.

Steps:
  1. crop the DEM to the study area plus a buffer, so upstream drainage outside it is counted
  2. condition it (fill pits and depressions, resolve flats) and route flow with D8 (pysheds)
  3. streams = cells whose contributing area exceeds stream_threshold_km2
  4. HAND = height above the nearest stream cell along the flow path; slope and TWI per pixel
  5. aggregate pixels whose centres fall in each H3 cell

All computations use the DEM's geographic grid with metric pixel sizes at the study latitude.
"""
from __future__ import annotations

import math
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Dict, Iterable, List, Tuple

import h3
import numpy as np
import pandas as pd
import rasterio
from rasterio.merge import merge
from rasterio.windows import from_bounds

NODATA = -9999.0
MIN_SLOPE_RAD = math.radians(0.1)     # keeps TWI finite on flat ground
WATER_ELEV_M = 0.0


@dataclass(frozen=True)
class TerrainConfig:
    buffer_deg: float = 0.05            # about 5.5 km
    stream_threshold_km2: float = 0.5
    hand_low_m: float = 1.0


@dataclass
class TerrainRasters:
    elev: np.ndarray        # original DEM (m)
    hand: np.ndarray        # m
    slope_deg: np.ndarray
    twi: np.ndarray
    acc_km2: np.ndarray     # contributing area
    transform: "rasterio.Affine"
    fdir: Optional[np.ndarray] = None   # D8 flow direction, pysheds coding (64 N, 128 NE, 1 E, 2 SE, 4 S, 8 SW, 16 W, 32 NW)


def crop(tile_paths: Iterable[Path], bounds: Tuple[float, float, float, float], out: Path) -> Path:
    """Mosaic tiles if needed, crop to bounds (min_lon, min_lat, max_lon, max_lat), write a GeoTIFF."""
    srcs = [rasterio.open(p) for p in tile_paths]
    try:
        if len(srcs) == 1:
            s = srcs[0]
            win = from_bounds(*bounds, transform=s.transform).round_offsets().round_lengths()
            data, transform = s.read(1, window=win), s.window_transform(win)
            crs = s.crs
        else:
            arr, transform = merge(srcs, bounds=bounds)
            data, crs = arr[0], srcs[0].crs
    finally:
        for s in srcs:
            s.close()
    data = np.where(np.isfinite(data), data, NODATA).astype("float32")
    with rasterio.open(out, "w", driver="GTiff", height=data.shape[0], width=data.shape[1], count=1,
                       dtype="float32", crs=crs, transform=transform, nodata=NODATA) as dst:
        dst.write(data, 1)
    return out


def pixel_size_m(transform, lat: float) -> Tuple[float, float]:
    """(dx, dy) in metres for a geographic grid at latitude lat."""
    dx = abs(transform.a) * 111_320 * math.cos(math.radians(lat))
    dy = abs(transform.e) * 110_574
    return dx, dy


def compute(dem_path: Path, cfg: TerrainConfig) -> TerrainRasters:
    from pysheds.grid import Grid

    grid = Grid.from_raster(str(dem_path))
    dem = grid.read_raster(str(dem_path))
    conditioned = grid.resolve_flats(grid.fill_depressions(grid.fill_pits(dem)))
    fdir = grid.flowdir(conditioned)
    acc_r = grid.accumulation(fdir)               # pysheds Raster; keep the type for compute_hand

    with rasterio.open(dem_path) as src:
        transform = src.transform
        elev = src.read(1).astype("float64")
    mid_lat = transform.f + transform.e * elev.shape[0] / 2
    dx, dy = pixel_size_m(transform, mid_lat)
    acc = np.asarray(acc_r, dtype="float64")
    acc_km2 = acc * dx * dy / 1e6

    threshold_pixels = cfg.stream_threshold_km2 * 1e6 / (dx * dy)
    hand = np.asarray(grid.compute_hand(fdir, conditioned, acc_r >= threshold_pixels), dtype="float64")

    gy, gx = np.gradient(np.where(elev == NODATA, np.nan, elev), dy, dx)
    slope = np.arctan(np.hypot(gx, gy))
    # Specific catchment area: contributing area per unit contour width.
    sca = (acc + 1) * dx * dy / ((dx + dy) / 2)
    twi = np.log(sca / np.tan(np.maximum(slope, MIN_SLOPE_RAD)))

    return TerrainRasters(elev=elev, hand=hand, slope_deg=np.degrees(slope), twi=twi,
                          acc_km2=acc_km2, transform=transform, fdir=np.asarray(fdir, dtype="int64"))


def pixel_cells(r: TerrainRasters, resolution: int, cells: Iterable[str]) -> pd.DataFrame:
    """One row per pixel whose centre falls in one of the given cells."""
    wanted = set(cells)
    lats = r.transform.f + r.transform.e * (np.arange(r.elev.shape[0]) + 0.5)
    lons = r.transform.c + r.transform.a * (np.arange(r.elev.shape[1]) + 0.5)
    # Only test pixels inside the cells' bounding box.
    bounds = np.array([h3.cell_to_latlng(c) for c in wanted])
    pad = 0.01
    rows = np.where((lats >= bounds[:, 0].min() - pad) & (lats <= bounds[:, 0].max() + pad))[0]
    cols = np.where((lons >= bounds[:, 1].min() - pad) & (lons <= bounds[:, 1].max() + pad))[0]
    recs: List[Dict] = []
    for i in rows:
        for j in cols:
            c = h3.latlng_to_cell(float(lats[i]), float(lons[j]), resolution)
            if c in wanted:
                recs.append({"cell_id": c, "row": i, "col": j})
    df = pd.DataFrame(recs)
    for name in ("elev", "hand", "slope_deg", "twi"):
        df[name] = getattr(r, name)[df.row, df.col]
    return df


def cell_features(pixels: pd.DataFrame, cfg: TerrainConfig) -> pd.DataFrame:
    valid = pixels[pixels.elev != NODATA]
    g = valid.groupby("cell_id")
    out = pd.DataFrame({
        "phy_elev_mean": g.elev.mean(),
        "phy_hand_p10": g.hand.quantile(0.10),
        "phy_hand_median": g.hand.median(),
        "phy_low_hand_frac": g.hand.apply(lambda s: float((s < cfg.hand_low_m).mean())),
        "phy_twi_mean": g.twi.mean(),
        "phy_slope_mean": g.slope_deg.mean(),
        # Lagoon and other open water sit at or below 0 m in FABDEM. A proxy until a land-cover
        # water mask is added; waterfront communities (e.g. Makoko) make these cells matter.
        "phy_water_frac": g.elev.apply(lambda s: float((s <= WATER_ELEV_M).mean())),
        "n_pixels": g.size(),
    })
    return out.reset_index()
