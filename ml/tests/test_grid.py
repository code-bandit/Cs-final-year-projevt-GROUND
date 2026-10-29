import json

import h3
import pandas as pd
import pytest

from ground.config import ConfigError, StudyArea
from ground.spatial import grid

# A small box used only to exercise the code; it is not the pilot area (D-001 is open).
BOX = (3.30, 6.45, 3.45, 6.60)


def test_bbox_cells_are_at_the_configured_resolution():
    cells = grid.cells_for_geometry(grid.bbox_polygon(*BOX), 7)
    assert cells == sorted(set(cells))
    assert all(h3.get_resolution(c) == 7 for c in cells)
    for c in cells:
        lat, lng = h3.cell_to_latlng(c)
        assert BOX[0] <= lng <= BOX[2] and BOX[1] <= lat <= BOX[3]


def test_cells_table_matches_core_cells_and_has_cv_blocks():
    t = grid.cells_table(grid.cells_for_geometry(grid.bbox_polygon(*BOX), 7), "test-grid")
    assert {"cell_id", "grid_version", "geom_wkt", "cv_block"} <= set(t.columns)
    assert t.area_km2.between(4, 6).all()           # res-7 cells are about 5 km²
    assert all(h3.get_resolution(b) == 5 for b in t.cv_block)
    first = t.geom_wkt.iloc[0]
    assert first.startswith("POLYGON((")
    coords = first[len("POLYGON(("):-2].split(", ")
    assert coords[0] == coords[-1]                  # closed ring, lon lat order
    lon, lat = map(float, coords[0].split())
    assert 3 < lon < 4 and 6 < lat < 7


def test_boundary_file_feature_collection(tmp_path):
    fc = {"type": "FeatureCollection",
          "features": [{"type": "Feature", "properties": {}, "geometry": grid.bbox_polygon(*BOX)}]}
    p = tmp_path / "b.geojson"
    p.write_text(json.dumps(fc))
    area = StudyArea(name="t", bbox=None, boundary_geojson=p)
    assert grid.cells_for_geometry(grid.study_area_geometry(area), 7)


def test_pilot_grid_is_the_expected_size(experiment):
    """Guards against the boundary or resolution changing silently (D-001)."""
    from conftest import CONFIGS
    from ground.config import load_study_area
    geom = grid.study_area_geometry(load_study_area(CONFIGS / "study_area.yaml"))
    t = grid.cells_table(grid.cells_for_geometry(geom, experiment.h3_resolution),
                         experiment.grid_version, experiment.cv_block_resolution)
    assert len(t) == 55 and t.cv_block.nunique() == 14
    assert t.centroid_lat.between(6.45, 6.57).all() and t.centroid_lon.between(3.35, 3.42).all()


def test_unset_study_area_explains_what_to_do():
    with pytest.raises(ConfigError, match="D-001"):
        grid.study_area_geometry(StudyArea(None, None, None))


def test_cli_writes_csv(tmp_path):
    sa = tmp_path / "study_area.yaml"
    sa.write_text(f"name: t\nbbox: {list(BOX)}\nboundary_geojson: null\n")
    from conftest import CONFIGS
    out = tmp_path / "cells.csv"
    grid.main(["--study-area", str(sa), "--experiment", str(CONFIGS / "experiment.yaml"), "--out", str(out)])
    assert len(pd.read_csv(out)) > 0
