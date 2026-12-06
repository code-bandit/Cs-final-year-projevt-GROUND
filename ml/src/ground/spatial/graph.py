"""Cell graph for the GNN (Chapter 3.4): drainage edges downhill and road edges between neighbours.

drainage  directed u -> v: water leaves pixels of cell u for pixels of cell v (D8 flow directions from
          the conditioned DEM, D-013). Weight = contributing area (km²) carried across, so a channel
          draining a large catchment counts for more than a few roof-edge pixels.
road      undirected u - v: a major road (tertiary or above, from the dated OSM snapshot, D-015)
          runs from cell u into cell v. Weight = number of roads crossing.

Both are static: they come from the DEM and a pre-hold-out map, never from anything after issue time.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Sequence

import h3
import numpy as np
import pandas as pd

# pysheds D8 coding -> (row, col) step
D8 = {64: (-1, 0), 128: (-1, 1), 1: (0, 1), 2: (1, 1), 4: (1, 0), 8: (1, -1), 16: (0, -1), 32: (-1, -1)}
MAJOR_ROADS = ("motorway", "trunk", "primary", "secondary", "tertiary",
               "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link")


def drainage_edges(fdir: np.ndarray, acc_km2: np.ndarray, pixels: pd.DataFrame) -> pd.DataFrame:
    """pixels: cell_id, row, col (terrain.pixel_cells). Returns src, dst, weight (km² crossing)."""
    cell_at = {(r, c): cid for cid, r, c in zip(pixels.cell_id, pixels.row, pixels.col)}
    flows: Dict[tuple, float] = {}
    for cid, r, c in zip(pixels.cell_id, pixels.row, pixels.col):
        step = D8.get(int(fdir[r, c]))
        if step is None:                       # pit, flat or nodata: no outflow
            continue
        dst = cell_at.get((r + step[0], c + step[1]))
        if dst is None or dst == cid:          # stays in the cell, or leaves the pilot
            continue
        flows[(cid, dst)] = flows.get((cid, dst), 0.0) + float(acc_km2[r, c])
    out = pd.DataFrame([(s, d, w) for (s, d), w in flows.items()], columns=["src", "dst", "weight"])
    out["kind"] = "drainage"
    return out


def _densify(lat_lon: Sequence[tuple], step_deg: float = 0.0004) -> List[tuple]:
    """Points every ~45 m along a line, so no cell it crosses is skipped."""
    pts = []
    for (a, b), (c, d) in zip(lat_lon, lat_lon[1:]):
        n = max(1, int(np.ceil(max(abs(c - a), abs(d - b)) / step_deg)))
        pts += [(a + (c - a) * k / n, b + (d - b) * k / n) for k in range(n)]
    return pts + [lat_lon[-1]] if lat_lon else pts


def road_edges(road_elements: Iterable[dict], cells: Iterable[str], resolution: int,
               classes: Sequence[str] = MAJOR_ROADS) -> pd.DataFrame:
    """OSM ways (with geometry) -> undirected edges between neighbouring pilot cells. Bridges are
    kept: a bridge still carries traffic (and blocked traffic) between the cells it joins."""
    wanted = set(cells)
    counts: Dict[tuple, int] = {}
    for e in road_elements:
        if e.get("type") != "way" or e.get("tags", {}).get("highway") not in classes:
            continue
        geom = [(p["lat"], p["lon"]) for p in e.get("geometry", []) if p]
        seq = [h3.latlng_to_cell(a, b, resolution) for a, b in _densify(geom)]
        seen = set()
        for u, v in zip(seq, seq[1:]):
            if u != v and u in wanted and v in wanted and h3.are_neighbor_cells(u, v):
                key = tuple(sorted((u, v)))
                if key not in seen:            # count each road once per pair
                    seen.add(key)
                    counts[key] = counts.get(key, 0) + 1
    rows = []
    for (u, v), n in counts.items():
        rows += [(u, v, float(n)), (v, u, float(n))]
    out = pd.DataFrame(rows, columns=["src", "dst", "weight"])
    out["kind"] = "road"
    return out


def adjacency(edges: pd.DataFrame, cell_ids: Sequence[str], kind: str) -> np.ndarray:
    """Row-normalised matrix A with A[v, u] = share of v's incoming weight from u, so A @ X
    averages each cell's neighbours (upstream cells, for drainage)."""
    idx = {c: i for i, c in enumerate(cell_ids)}
    A = np.zeros((len(cell_ids), len(cell_ids)))
    for s, d, w in edges.loc[edges.kind == kind, ["src", "dst", "weight"]].itertuples(index=False):
        A[idx[d], idx[s]] += w
    rs = A.sum(axis=1, keepdims=True)
    return np.divide(A, rs, out=np.zeros_like(A), where=rs > 0)


def summary(edges: pd.DataFrame, cell_ids: Sequence[str]) -> Dict[str, object]:
    out: Dict[str, object] = {"cells": len(cell_ids)}
    for kind in ("drainage", "road"):
        e = edges[edges.kind == kind]
        n_edges = len(e) if kind == "drainage" else len(e) // 2
        touched = set(e.src) | set(e.dst)
        out[f"{kind}_edges"] = n_edges
        out[f"{kind}_isolated_cells"] = len(set(cell_ids) - touched)
    return out
