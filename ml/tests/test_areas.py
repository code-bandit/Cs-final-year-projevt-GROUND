"""Cell names from OSM neighbourhood points (D-037)."""
import pandas as pd

from ground.ingest import areas


def cells(*pts):
    return pd.DataFrame([{"cell_id": f"c{i}", "centroid_lat": la, "centroid_lon": lo} for i, (la, lo) in enumerate(pts)])


def place(name, lat, lon, kind="suburb", i=1):
    return {"id": i, "lat": lat, "lon": lon, "tags": {"place": kind, "name": name}}


def test_nearest_cell_gets_plain_name_others_get_direction():
    pts = areas.places([place("Akoka", 6.52, 3.39)])
    t = areas.name_cells(cells((6.52, 3.39), (6.525, 3.39), (6.52, 3.396)), pts).set_index("cell_id").area_name
    assert t["c0"] == "Akoka"
    assert t["c1"] == "Akoka North"
    assert t["c2"] == "Akoka East"


def test_names_are_unique_when_two_cells_share_a_direction():
    pts = areas.places([place("Yaba", 6.50, 3.38)])
    t = areas.name_cells(cells((6.50, 3.38), (6.505, 3.38), (6.51, 3.38)), pts)
    assert t.area_name.is_unique
    assert set(t.area_name) == {"Yaba", "Yaba North", "Yaba North (2)"}


def test_far_cells_are_named_by_direction_from_the_place():
    pts = areas.places([place("Makoko", 6.49, 3.39)])
    t = areas.name_cells(cells((6.49, 3.39), (6.49, 3.42)), pts, near_km=1.5).set_index("cell_id").area_name
    assert t["c1"] == "East of Makoko"


def test_each_cell_takes_the_nearest_place():
    pts = areas.places([place("Onike", 6.51, 3.38, i=1), place("Iwaya", 6.51, 3.40, i=2)])
    t = areas.name_cells(cells((6.51, 3.381), (6.51, 3.399)), pts).set_index("cell_id").area_name
    assert t["c0"] == "Onike" and t["c1"] == "Iwaya"


def test_display_uses_common_spelling_and_skips_duplicates_and_non_places():
    els = [place("Oworonṣoki", 6.55, 3.40, i=1), place("Oworonṣoki", 6.551, 3.401, i=2),
           {"id": 3, "lat": 6.5, "lon": 3.4, "tags": {"amenity": "school", "name": "A School"}}]
    pts = areas.places(els)
    assert [p["name"] for p in pts] == ["Oworonshoki"]


def test_load_missing_file_is_empty(tmp_path):
    assert areas.load(tmp_path / "nope.csv") == {}
    f = tmp_path / "a.csv"
    f.write_text("cell_id,area_name\nx,Akoka\n")
    assert areas.load(f) == {"x": "Akoka"}
