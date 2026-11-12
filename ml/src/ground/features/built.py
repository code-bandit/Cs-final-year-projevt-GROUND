"""Built-environment proxy per cell from OpenStreetMap (§7, D-015). Static, dated by the snapshot.

built_impervious_frac     mapped impervious share of the cell: union of building footprints,
                          road surfaces (centre line buffered by a width per highway class) and
                          parking areas. A lower bound: unmapped yards and lanes are missing.
built_building_frac       building footprint share of the cell
built_building_per_km2    buildings whose centroid is in the cell, per km²
built_road_km_per_km2     drivable road length per km²
built_drain_km_per_km2    mapped drain, ditch and canal length per km² (OSM drain mapping is sparse)

Shares use the whole cell area, water included; phy_water_frac says how much of it is lagoon.
Bridges and tunnels are left out: their surface doesn't drain into the cell.

Geometry is done in a local equirectangular projection (metres) centred on the pilot; over
~10 km at 6.5° N the area error is far below 0.1 %, so no projection library is needed.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import h3
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

M_PER_DEG_LAT = 110_574.0
M_PER_DEG_LON_EQ = 111_320.0


@dataclass(frozen=True)
class Projection:
    lat0: float
    lon0: float

    def xy(self, lat: float, lon: float) -> Tuple[float, float]:
        return ((lon - self.lon0) * M_PER_DEG_LON_EQ * math.cos(math.radians(self.lat0)),
                (lat - self.lat0) * M_PER_DEG_LAT)


def cell_polygons(cell_ids: Sequence[str], proj: Projection) -> Dict[str, Polygon]:
    return {c: Polygon([proj.xy(lat, lon) for lat, lon in h3.cell_to_boundary(c)]) for c in cell_ids}


# ---------------------------------------------------------------- OSM elements -> shapes


def _line(geom: List[Dict[str, float]], proj: Projection) -> Optional[LineString]:
    pts = [proj.xy(p["lat"], p["lon"]) for p in geom if p]
    return LineString(pts) if len(pts) >= 2 else None


def _closed_polygon(geom: List[Dict[str, float]], proj: Projection) -> Optional[Polygon]:
    pts = [proj.xy(p["lat"], p["lon"]) for p in geom if p]
    if len(pts) < 4 or pts[0] != pts[-1]:
        return None
    return shapely.make_valid(Polygon(pts))


def area_shapes(els: Iterable[Dict[str, Any]], proj: Projection) -> List[Any]:
    """Polygons from closed ways and multipolygon relations (outer rings minus inner rings).
    Unclosed ways tagged as areas are mapping errors and are dropped."""
    out = []
    for e in els:
        if e["type"] == "way":
            p = _closed_polygon(e.get("geometry", []), proj)
        elif e["type"] == "relation":
            rings = {"outer": [], "inner": []}
            for m in e.get("members", []):
                if m.get("type") == "way" and m.get("geometry"):
                    ln = _line(m["geometry"], proj)
                    if ln is not None:
                        rings["inner" if m.get("role") == "inner" else "outer"].append(ln)
            outer = unary_union(list(polygonize(rings["outer"]))) if rings["outer"] else None
            inner = unary_union(list(polygonize(rings["inner"]))) if rings["inner"] else None
            p = outer.difference(inner) if (outer is not None and inner is not None) else outer
        else:
            p = None
        if p is not None and not p.is_empty and p.area > 0:
            out.append(p)
    return out


def line_shapes(els: Iterable[Dict[str, Any]], proj: Projection, exclude_structures: bool = True) -> List[Tuple[Any, Dict]]:
    out = []
    for e in els:
        if e["type"] != "way":
            continue
        tags = e.get("tags", {})
        if exclude_structures and (tags.get("bridge", "no") != "no" or tags.get("tunnel", "no") != "no"):
            continue
        ln = _line(e.get("geometry", []), proj)
        if ln is not None and ln.length > 0:
            out.append((ln, tags))
    return out


def road_surfaces(roads: List[Tuple[Any, Dict]], widths: Dict[str, float]) -> List[Any]:
    return [ln.buffer(widths[t["highway"]] / 2, cap_style="flat") for ln, t in roads if t.get("highway") in widths]


# ---------------------------------------------------------------- per-cell features


def _clip(tree: shapely.STRtree, shapes: Sequence[Any], cell: Polygon) -> List[Any]:
    idx = tree.query(cell, predicate="intersects")
    return [shapes[i].intersection(cell) for i in idx]


def cell_features(cells: Dict[str, Polygon], buildings: List[Any], roads: List[Tuple[Any, Dict]],
                  parking: List[Any], drains: List[Tuple[Any, Dict]], widths: Dict[str, float]) -> pd.DataFrame:
    road_lines = [ln for ln, t in roads if t.get("highway") in widths]
    surfaces = road_surfaces(roads, widths)
    drain_lines = [ln for ln, _ in drains]
    trees = {k: shapely.STRtree(v) if v else None for k, v in
             {"b": buildings, "r": road_lines, "s": surfaces, "p": parking, "d": drain_lines}.items()}
    centroids = shapely.points([b.centroid.coords[0] for b in buildings]) if buildings else np.array([])

    def clip(key: str, shapes: Sequence[Any], cell: Polygon) -> List[Any]:
        return _clip(trees[key], shapes, cell) if trees[key] is not None else []

    rows = []
    for cid, cell in cells.items():
        a_m2 = cell.area
        km2 = a_m2 / 1e6
        b = clip("b", buildings, cell)
        building_area = unary_union(b).area if b else 0.0
        imperv = b + clip("s", surfaces, cell) + clip("p", parking, cell)
        imperv_area = unary_union(imperv).area if imperv else 0.0
        n_build = int(shapely.contains(cell, centroids).sum()) if len(centroids) else 0
        road_km = sum(g.length for g in clip("r", road_lines, cell)) / 1000
        drain_km = sum(g.length for g in clip("d", drain_lines, cell)) / 1000
        rows.append({
            "cell_id": cid,
            "built_impervious_frac": min(imperv_area / a_m2, 1.0),
            "built_building_frac": min(building_area / a_m2, 1.0),
            "built_building_per_km2": n_build / km2,
            "built_road_km_per_km2": road_km / km2,
            "built_drain_km_per_km2": drain_km / km2,
            "n_buildings": n_build,
        })
    return pd.DataFrame(rows)
