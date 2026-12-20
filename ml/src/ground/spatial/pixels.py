"""Raster pixels to H3 cells, shared by the Sentinel-1 (D-026) and AlphaEarth (D-027) steps.

A pixel belongs to the cell that contains its centre. Pixels outside the pilot cells get "".
"""
from __future__ import annotations

from typing import Iterable, Sequence, Tuple

import h3
import numpy as np
from affine import Affine
from rasterio.warp import transform as warp_transform

UTM31N = "EPSG:32631"   # Lagos; both sources are read in this projection


def utm_bounds(lons: Sequence[float], lats: Sequence[float], buffer_m: float = 600.0,
               crs: str = UTM31N) -> Tuple[float, float, float, float]:
    """(minx, miny, maxx, maxy) in metres around the given points, plus a buffer that covers
    the cell edges (a res-8 cell reaches about 0.5 km from its centre)."""
    xs, ys = warp_transform("EPSG:4326", crs, list(lons), list(lats))
    return min(xs) - buffer_m, min(ys) - buffer_m, max(xs) + buffer_m, max(ys) + buffer_m


def pixel_cells(transform: Affine, width: int, height: int, crs: str, resolution: int,
                cells: Iterable[str]) -> np.ndarray:
    """(height, width) array of cell ids ("" outside the pilot) for a north-up or bottom-up grid."""
    cellset = set(cells)
    cols, rows = np.meshgrid(np.arange(width) + 0.5, np.arange(height) + 0.5)
    xs, ys = transform * (cols.ravel(), rows.ravel())
    lons, lats = warp_transform(crs, "EPSG:4326", list(xs), list(ys))
    out = np.array([h3.latlng_to_cell(la, lo, resolution) for la, lo in zip(lats, lons)], dtype=object)
    out[~np.isin(out, list(cellset))] = ""
    return out.reshape(height, width)
