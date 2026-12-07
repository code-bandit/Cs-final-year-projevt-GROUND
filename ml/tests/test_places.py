import h3

from ground.ingest import places

RES = 8
# Two neighbouring points in Yaba, about 1.1 km apart, in different res-8 cells.
A = (6.5095, 3.3711)
B = (6.5190, 3.3730)
CA, CB = h3.latlng_to_cell(*A, RES), h3.latlng_to_cell(*B, RES)


def street(name, pts, i=1):
    return {"type": "way", "id": i, "tags": {"name": name, "highway": "primary"},
            "geometry": [{"lat": a, "lon": b} for a, b in pts]}


def gaz():
    streets = [street("Herbert Macaulay Way", [A, B]),
               street("Herbert Macaulay Way", [B], i=2),               # a second OSM way of the same road
               street("Outside Road", [(7.0, 4.0)], i=3)]
    pois = [{"type": "node", "id": 10, "lat": B[0], "lon": B[1], "tags": {"name": "Yaba Bus Stop", "highway": "bus_stop"}},
            {"type": "node", "id": 11, "lat": A[0], "lon": A[1], "tags": {"name": "Akoka", "place": "suburb"}},
            {"type": "way", "id": 12, "center": {"lat": A[0], "lon": A[1]}, "tags": {"name": "Yaba Market", "amenity": "marketplace"}}]
    return places.gazetteer(streets, pois, [CA, CB], RES)


def test_normalise_expands_abbreviations_and_spelling_variants():
    assert places.normalise("Murtala Mohammed Rd.") == "murtala muhammed road"
    assert places.normalise("Somolu") == "shomolu"
    assert places.normalise("Herbert-Macaulay  St") == "herbert macaulay street"


def test_a_street_gets_one_row_per_cell_and_nothing_outside_the_pilot():
    g = gaz()
    s = g[g.kind == "street"]
    assert sorted(s.cell_id) == sorted([CA, CB]) and set(s.precision) == {"street"}
    assert "Outside Road" not in set(g.name)


def test_kinds_map_to_precisions():
    g = gaz().set_index("name")
    assert g.loc["Yaba Bus Stop", "precision"] == "exact"
    assert g.loc["Akoka", "precision"] == "neighbourhood"
    assert g.loc["Yaba Market", "kind"] == "landmark"


def test_lookup_tolerates_spelling_and_partial_names():
    g = gaz()
    assert places.lookup(g, "herbert macaulay").name.iloc[0] == "Herbert Macaulay Way"
    assert places.lookup(g, "Yaba bustop").name.iloc[0] == "Yaba Bus Stop"
    assert places.lookup(g, "Nowhere Close").empty


def test_near_picks_the_stretch_of_a_long_street():
    hits = places.lookup(gaz(), "Herbert Macaulay Way", near="Yaba Bus Stop")
    assert hits.cell_id.iloc[0] == CB and hits.near_km.iloc[0] == 0.0
    assert hits.near_km.is_monotonic_increasing


def test_query_is_dated_and_limited_to_the_bbox():
    from datetime import date

    q = places.query(date(2026, 3, 31), (6.4, 3.3, 6.6, 3.5))
    assert '[date:"2026-03-31T00:00:00Z"]' in q and "6.40000,3.30000,6.60000,3.50000" in q
    assert 'highway"="bus_stop"' in q and "out center" in q


def test_leads_rank_wet_windows_and_skip_dry_or_unobserved_ones():
    import pandas as pd

    from ground.ingest import evidence

    ws = pd.to_datetime(["2024-07-02 12:00", "2024-07-03 12:00", "2024-07-04 12:00"], utc=True)
    labels = pd.DataFrame({"window_start": list(ws) * 2,
                           "observed_rain_mm": [60.0, 2.0, None, 80.0, 4.0, None]})
    out = evidence.leads(labels, n=10, min_mm=20)
    assert len(out) == 1 and out.pilot_mean_mm.iloc[0] == 70.0 and out.wettest_cell_mm.iloc[0] == 80.0
    assert out.window_lagos.iloc[0] == "Tue 02 Jul 2024 13:00 to Wed 03 Jul 13:00"
    assert "cd_min:07/02/2024" in out.news_search.iloc[0] and "cd_max:07/04/2024" in out.news_search.iloc[0]
