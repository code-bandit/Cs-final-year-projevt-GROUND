import json

import numpy as np
import pandas as pd
import pytest

from ground.ingest import sentinel1 as s1
from ground.labels.protocol import ProtocolConfig, SarPass
from ground.labels.review import protocol_labels


class Resp:
    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body

    def raise_for_status(self):
        pass


def item(i, t):
    return {"id": f"S1A_{i}", "properties": {"datetime": t, "sat:orbit_state": "ascending", "sat:relative_orbit": 1},
            "assets": {"vv": {"href": f"https://x/{i}_vv.tif"}}}


def test_search_follows_next_pages_and_sorts_by_time():
    pages = [{"features": [item(2, "2024-07-03T05:30:00Z")],
              "links": [{"rel": "next", "body": {"token": "next:abc"}}]},
             {"features": [item(1, "2024-07-02T18:02:00Z"), item(2, "2024-07-03T05:30:00Z")], "links": []}]
    bodies = []

    def post(url, json, timeout):
        bodies.append(json)
        return Resp(pages[len(bodies) - 1])

    got = s1.search((3.3, 6.4, 3.5, 6.6), "2024-07-01", "2024-07-05", post)
    assert [p.item_id for p in got] == ["S1A_1", "S1A_2"]                 # deduplicated, oldest first
    assert bodies[0]["collections"] == ["sentinel-1-rtc"] and bodies[1] == {"token": "next:abc"}
    assert got[0].time == pd.Timestamp("2024-07-02 18:02", tz="UTC")


def test_db_conversion_and_water_mask_keep_missing_data_apart():
    db = s1.to_db(np.array([[0.001, 0.1], [0.0, np.nan]]))
    assert db[0, 0] == pytest.approx(-30) and db[0, 1] == pytest.approx(-10) and np.isnan(db[1]).all()
    m = s1.water_mask(db, -18)
    assert m.tolist() == [[1, 0], [255, 255]]


def test_permanent_water_needs_a_majority_and_enough_looks():
    wet, dry, nd = 1, 0, 255
    masks = [np.array([[wet, wet, dry, nd]]) for _ in range(4)] + [np.array([[wet, dry, dry, nd]]) for _ in range(2)]
    perm = s1.permanent_water(masks, share=0.5, min_obs=5)
    assert perm.tolist() == [[True, True, False, True]]                  # never-seen pixel can't be "new"


def test_cell_stats_count_new_water_on_open_land_only():
    pix = np.array([["a", "a", "a", "a"], ["b", "b", "", ""]], dtype=object)
    perm = np.array([[True, False, False, False], [False, False, False, False]])
    mask = np.array([[1, 1, 0, 255], [0, 0, 1, 1]], dtype="uint8")
    st = s1.cell_stats(mask, perm, pix).set_index("cell_id")
    assert st.loc["a"].tolist()[:3] == [3, 2, 1] and st.loc["a", "new_water_frac"] == 0.5   # lagoon pixel ignored
    assert st.loc["b", "n_new_water"] == 0 and "" not in st.index


def test_only_open_not_too_built_cells_can_vote():
    st = pd.DataFrame({"cell_id": ["a", "b", "c"], "n_land": [500, 500, 50], "n_new_water": [0, 30, 0],
                       "new_water_frac": [0.0, 0.06, 0.0]})
    imp = pd.Series({"a": 0.2, "b": 0.6, "c": 0.1})
    assert s1.usable(st, imp, 200, 0.3).tolist() == [True, False, False]
    assert s1.new_water(st, 0.02, 10).tolist() == [False, True, False]


def test_sar_negative_needs_heavy_rain_and_a_usable_pass_in_time():
    w = pd.Timestamp("2024-07-02 12:00", tz="UTC")
    windows = pd.DataFrame({"cell_id": ["a", "a", "b"], "window_start": [w, w + pd.Timedelta(days=1), w],
                            "window_end": [w + pd.Timedelta(days=1), w + pd.Timedelta(days=2), w + pd.Timedelta(days=1)],
                            "split": "train"})
    rain = pd.DataFrame({"cell_id": ["a", "a", "b"], "window_start": windows.window_start,
                         "rain_mm": [60.0, 25.0, 60.0], "rain_product": "imerg-final"})
    sar = {"a": [SarPass(w + pd.Timedelta(hours=17), False)], "b": [SarPass(w + pd.Timedelta(hours=17), True)]}
    lab = protocol_labels(windows, [], ProtocolConfig("v1", sar_could_flood_mm=20.0), rain, sar)
    assert lab.label.iloc[0] == 0 and lab.negative_basis.iloc[0] == "sar_no_new_water"
    assert pd.isna(lab.label.iloc[1])                                     # the pass is before this window starts
    assert pd.isna(lab.label.iloc[2])                                     # new water seen: no negative
    assert (lab.rain_product == "imerg-final").all()


def test_cache_writes_mask_and_manifest(tmp_path):
    c = s1.Cache(tmp_path / "m", tmp_path / "manifest.jsonl")
    p = s1.Pass("S1A_x", pd.Timestamp("2024-07-03", tz="UTC"), "ascending", 1, "https://x")
    c.save(p, np.array([[1, 0]], dtype="uint8"), {"grid_m": 20})
    assert c.load("S1A_x").tolist() == [[1, 0]] and c.load("other") is None
    rec = json.loads((tmp_path / "manifest.jsonl").read_text())
    assert rec["provider"] == "microsoft-planetary-computer" and json.loads(rec["query"])["item"] == "S1A_x"
