"""H3 grid for the study area (§5.2, D-001).

A cell is included when its centre falls inside the boundary (h3.geo_to_cells semantics).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List

import h3
import pandas as pd

from ground.config import ConfigError, StudyArea, load_experiment, load_study_area


def bbox_polygon(min_lon: float, min_lat: float, max_lon: float, max_lat: float) -> Dict[str, Any]:
    ring = [[min_lon, min_lat], [max_lon, min_lat], [max_lon, max_lat], [min_lon, max_lat], [min_lon, min_lat]]
    return {"type": "Polygon", "coordinates": [ring]}


def load_boundary(path: Path) -> Dict[str, Any]:
    """Read a GeoJSON Polygon/MultiPolygon, or a Feature/FeatureCollection holding exactly one."""
    with open(path, encoding="utf8") as fh:
        g = json.load(fh)
    if g.get("type") == "FeatureCollection":
        if len(g["features"]) != 1:
            raise ConfigError(f"{path}: expected one boundary feature, found {len(g['features'])}")
        g = g["features"][0]
    if g.get("type") == "Feature":
        g = g["geometry"]
    if g.get("type") not in ("Polygon", "MultiPolygon"):
        raise ConfigError(f"{path}: boundary must be a Polygon or MultiPolygon, got {g.get('type')}")
    return g


def study_area_geometry(area: StudyArea) -> Dict[str, Any]:
    if area.boundary_geojson is not None:
        return load_boundary(area.boundary_geojson)
    if area.bbox is not None:
        return bbox_polygon(*area.bbox)
    raise ConfigError("study_area.yaml has neither boundary_geojson nor bbox; choose the pilot area (D-001)")


def cells_for_geometry(geometry: Dict[str, Any], resolution: int) -> List[str]:
    cells = sorted(h3.geo_to_cells(geometry, resolution))
    if not cells:
        raise ConfigError(f"no H3 resolution-{resolution} cell centres fall inside the study area")
    return cells


def cell_polygon_wkt(cell: str) -> str:
    """Cell boundary as a closed WKT polygon in lon/lat order (EPSG:4326)."""
    ring = [(lng, lat) for lat, lng in h3.cell_to_boundary(cell)]
    ring.append(ring[0])
    return "POLYGON((" + ", ".join(f"{lng:.7f} {lat:.7f}" for lng, lat in ring) + "))"


def cells_table(cells: Iterable[str], grid_version: str, block_resolution: int = 5) -> pd.DataFrame:
    """One row per cell, matching core.cells plus the spatial-CV block (§9.1)."""
    rows = []
    for c in cells:
        lat, lng = h3.cell_to_latlng(c)
        rows.append(
            {
                "cell_id": c,
                "grid_version": grid_version,
                "geom_wkt": cell_polygon_wkt(c),
                "centroid_lat": lat,
                "centroid_lon": lng,
                "area_km2": h3.cell_area(c, unit="km^2"),
                "cv_block": h3.cell_to_parent(c, block_resolution),
            }
        )
    return pd.DataFrame(rows)


def main(argv: "List[str] | None" = None) -> None:
    ap = argparse.ArgumentParser(description="Build the H3 grid for the study area.")
    ap.add_argument("--study-area", required=True)
    ap.add_argument("--experiment", required=True)
    ap.add_argument("--out", required=True, help="output .parquet or .csv")
    args = ap.parse_args(argv)

    exp = load_experiment(args.experiment)
    geom = study_area_geometry(load_study_area(args.study_area))
    table = cells_table(cells_for_geometry(geom, exp.h3_resolution), exp.grid_version, exp.cv_block_resolution)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix == ".csv":
        table.to_csv(out, index=False)
    else:
        table.to_parquet(out, index=False)
    print(f"{len(table)} cells at resolution {exp.h3_resolution} "
          f"({table.area_km2.sum():.1f} km², {table.cv_block.nunique()} CV blocks) -> {out}")


if __name__ == "__main__":
    main()
