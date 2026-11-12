from datetime import date

import h3
import pytest
from shapely.geometry import Polygon

from ground.features import built
from ground.ingest import osm

CELL = h3.latlng_to_cell(6.50, 3.39, 8)
LAT0, LON0 = h3.cell_to_latlng(CELL)
PROJ = built.Projection(LAT0, LON0)
WIDTHS = {"residential": 6.0}


def deg(dx_m, dy_m):
    """Metres from the cell centre -> (lat, lon)."""
    import math
    return (LAT0 + dy_m / built.M_PER_DEG_LAT,
            LON0 + dx_m / (built.M_PER_DEG_LON_EQ * math.cos(math.radians(LAT0))))


def square_way(x, y, side, tags, wid=1):
    pts = [deg(x, y), deg(x + side, y), deg(x + side, y + side), deg(x, y + side), deg(x, y)]
    return {"type": "way", "id": wid, "tags": tags, "geometry": [{"lat": a, "lon": b} for a, b in pts]}


def line_way(x0, x1, y, tags, wid=1):
    return {"type": "way", "id": wid, "tags": tags,
            "geometry": [{"lat": a, "lon": b} for a, b in (deg(x0, y), deg(x1, y))]}


def feats(buildings=(), roads=(), parking=(), drains=()):
    cells = built.cell_polygons([CELL], PROJ)
    return built.cell_features(cells, built.area_shapes(buildings, PROJ), built.line_shapes(roads, PROJ),
                               built.area_shapes(parking, PROJ),
                               built.line_shapes(drains, PROJ, exclude_structures=False), WIDTHS).iloc[0]


def test_projection_matches_h3_cell_area():
    a = built.cell_polygons([CELL], PROJ)[CELL].area / 1e6
    assert a == pytest.approx(h3.cell_area(CELL, unit="km^2"), rel=0.01)


def test_building_footprint_share_and_count():
    cell_m2 = built.cell_polygons([CELL], PROJ)[CELL].area
    f = feats(buildings=[square_way(0, 0, 20, {"building": "yes"}, 1), square_way(50, 50, 10, {"building": "yes"}, 2)])
    assert f.built_building_frac == pytest.approx(500 / cell_m2, rel=0.01)
    assert f.n_buildings == 2


def test_overlaps_are_not_counted_twice():
    b = square_way(0, 0, 20, {"building": "yes"}, 1)
    p = square_way(0, 0, 20, {"amenity": "parking"}, 2)       # same footprint mapped as parking too
    f = feats(buildings=[b], parking=[p])
    assert f.built_impervious_frac == pytest.approx(f.built_building_frac, rel=1e-6)


def test_roads_add_surface_and_length_but_bridges_do_not():
    cell_m2 = built.cell_polygons([CELL], PROJ)[CELL].area
    road = line_way(-100, 100, 0, {"highway": "residential"}, 1)
    f = feats(roads=[road])
    assert f.built_road_km_per_km2 == pytest.approx(0.2 / (cell_m2 / 1e6), rel=0.01)
    assert f.built_impervious_frac == pytest.approx(200 * 6 / cell_m2, rel=0.01)
    bridge = line_way(-100, 100, 0, {"highway": "residential", "bridge": "yes"}, 2)
    assert feats(roads=[bridge]).built_road_km_per_km2 == 0


def test_shapes_are_clipped_to_the_cell():
    cell_m2 = built.cell_polygons([CELL], PROJ)[CELL].area
    huge = square_way(-5000, -5000, 10000, {"amenity": "parking"})
    assert feats(parking=[huge]).built_impervious_frac == pytest.approx(1.0)
    assert cell_m2 > 0


def test_multipolygon_relation_subtracts_its_courtyard():
    outer = square_way(0, 0, 40, {}, 10)["geometry"]
    inner = square_way(10, 10, 20, {}, 11)["geometry"]
    rel = {"type": "relation", "id": 5, "tags": {"building": "yes", "type": "multipolygon"},
           "members": [{"type": "way", "role": "outer", "geometry": outer},
                       {"type": "way", "role": "inner", "geometry": inner}]}
    (shape,) = built.area_shapes([rel], PROJ)
    assert shape.area == pytest.approx(1600 - 400, rel=0.01)


def test_unclosed_building_way_is_dropped():
    w = square_way(0, 0, 20, {"building": "yes"})
    w["geometry"] = w["geometry"][:-1]
    assert built.area_shapes([w], PROJ) == []


def test_queries_are_dated_and_tiles_cover_the_box():
    q = osm.query(date(2026, 3, 31), (6.4, 3.3, 6.6, 3.5), ["residential"])
    assert '[date:"2026-03-31T00:00:00Z"]' in q and q.endswith("out geom;")
    cats = osm.split([{"type": "way", "id": 1, "tags": {"building": "yes", "amenity": "parking"}},
                      {"type": "way", "id": 2, "tags": {"highway": "footway"}},
                      {"type": "way", "id": 3, "tags": {"highway": "residential"}}], ["residential"])
    assert [len(cats[k]) for k in ("buildings", "parking", "roads", "drains")] == [1, 1, 1, 0]
    t = osm.tiles((0.0, 0.0, 1.0, 2.0), 2)
    assert len(t) == 4 and t[0] == (0.0, 0.0, 0.5, 1.0) and t[-1] == (0.5, 1.0, 1.0, 2.0)
    assert len(osm.unique([{"type": "way", "id": 1}, {"type": "way", "id": 1}, {"type": "relation", "id": 1}])) == 2


def test_snapshot_on_or_after_holdout_is_refused(experiment):
    from ground import pipeline
    with pytest.raises(SystemExit, match="not before the hold-out"):
        pipeline.step_built(experiment, experiment.splits.holdout[0])
