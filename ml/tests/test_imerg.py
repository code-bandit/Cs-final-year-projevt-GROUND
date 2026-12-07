from datetime import date

import pandas as pd
import pytest
from conftest import utc

from ground.ingest import imerg, rainfall_obs

DAY = date(2024, 6, 1)
SLAB = {"i0": 1833, "i1": 1834, "j0": 964, "j1": 965}


def name(slot, prefix="3B-HHR-E", ver="V07B", day="20240601"):
    mins = int(slot[:2]) * 60 + int(slot[2:4])
    return f"{prefix}.MS.MRG.3IMERG.{day}-S{slot}-E{slot[:2]}{int(slot[2:4]) + 29:02d}59.{mins:04d}.{ver}.HDF5"


def slots(n=48):
    return [f"{h:02d}{m:02d}00" for h in range(24) for m in (0, 30)][:n]


def catalog(names):
    # Each name appears several times on the real page (links to .html, .dmr, ...).
    return "".join(f'<a href="{n}.dmr.html">{n}</a> <a href="{n}.html">x</a>\n' for n in names)


def ascii_body(values, lon=(3.35, 3.45), lat=(6.45, 6.55)):
    lines = ["Dataset {", "    Float32 precipitation[time = 1][lon = 2][lat = 2];", "} x.HDF5;",
             "-" * 57, "precipitation[1][2][2]"]
    for a, row in enumerate(values):
        lines.append(f"[0][{a}], " + ", ".join(str(v) for v in row))
    lines += ["", "lon[2]", ", ".join(["lon"] + [str(x) for x in lon]),
              "", "lat[2]", ", ".join(["lat"] + [str(x) for x in lat])]
    return "\n".join(lines)


class FakeClient:
    def __init__(self, names, values=None, missing=()):
        self.names, self.missing, self.calls = names, set(missing), []
        self.values = values or [[2.0, 0.0], [-9999.9, 1.0]]

    def get_public(self, url):
        """CMR granule search: titles are '<short name>:<file name>'."""
        self.calls.append(url)
        import json
        return json.dumps({"feed": {"entry": [{"title": f"GPM_3IMERGHHE.07:{n}"} for n in self.names]}})

    def get(self, url, allow_404=False):
        self.calls.append(url)
        if url.endswith("contents.html"):
            return catalog(self.names)
        if any(m in url for m in self.missing):
            return None
        return ascii_body(self.values)


# ---------------------------------------------------------------- grid


def test_pixel_indices_match_the_imerg_grid():
    # Centres are at -179.95 + 0.1 i; Lagos pilot falls in lon 1833-1834, lat 964-965.
    assert imerg.lon_index(3.366) == 1833 and imerg.lon_index(3.409) == 1834
    assert imerg.lat_index(6.468) == 964 and imerg.lat_index(6.551) == 965
    assert imerg.pixel_centre(1833, 964) == (3.35, 6.45)


def test_every_cell_gets_the_pixel_containing_its_centroid():
    cells = pd.DataFrame({"cell_id": ["a", "b"], "centroid_lat": [6.46, 6.52], "centroid_lon": [3.37, 3.405]})
    px = imerg.cell_pixels(cells).set_index("cell_id").imerg_pixel
    assert px["a"] == "1833_964" and px["b"] == "1834_965"
    assert imerg.slab_for(cells.centroid_lat, cells.centroid_lon) == SLAB


def test_wrong_grid_coordinates_fail_loudly():
    parsed = imerg.parse_ascii(ascii_body([[0, 0], [0, 0]], lon=(3.3, 3.4)))
    with pytest.raises(imerg.EarthdataError, match="grid assumption"):
        imerg.check_grid(parsed, SLAB)


# ---------------------------------------------------------------- catalog and parsing


def test_catalog_keeps_one_file_per_slot_and_the_latest_version():
    names = [name(s) for s in slots(3)] + [name("000000", ver="V07A"),
                                           name("000000", prefix="3B-HHR-L"),
                                           name("000000", day="20240602")]
    files = imerg.parse_catalog(catalog(names), "imerg-early", DAY)
    assert [f["slot"] for f in files] == ["000000", "003000", "010000"]
    assert all(f["version"] == "V07B" for f in files)


def test_final_and_early_names_are_not_confused():
    names = [name("000000", prefix="3B-HHR"), name("000000", prefix="3B-HHR-E")]
    assert [f["name"].split(".")[0] for f in imerg.parse_catalog(catalog(names), "imerg-final", DAY)] == ["3B-HHR"]


def test_ascii_is_parsed_lon_major():
    p = imerg.parse_ascii(ascii_body([[1.0, 2.0], [3.0, 4.0]]))
    assert p["precipitation"] == [[1.0, 2.0], [3.0, 4.0]]          # [lon][lat]
    assert p["lon"] == [3.35, 3.45] and p["lat"] == [6.45, 6.55]


def test_login_page_is_not_mistaken_for_data():
    with pytest.raises(imerg.EarthdataError):
        imerg.parse_ascii("<html><title>Earthdata Login</title></html>")


# ---------------------------------------------------------------- download and rows


def test_day_is_fetched_once_then_served_from_cache(tmp_path):
    client = FakeClient([name(s) for s in slots()])
    rec = imerg.fetch_day(client, "imerg-early", DAY, SLAB, tmp_path, tmp_path / "m.jsonl", workers=2)
    assert len(rec["files"]) == 48 and len(client.calls) == 49        # catalog + 48 files
    again = imerg.fetch_day(client, "imerg-early", DAY, SLAB, tmp_path, tmp_path / "m.jsonl")
    assert again == rec and len(client.calls) == 49
    assert len((tmp_path / "m.jsonl").read_text().splitlines()) == 1


def test_rates_become_depths_and_gaps_stay_gaps(tmp_path):
    client = FakeClient([name(s) for s in slots(4)], missing=["S003000"])
    rec = imerg.fetch_day(client, "imerg-early", DAY, SLAB, tmp_path, tmp_path / "m.jsonl")
    rows = imerg.day_to_rows(rec)
    assert sorted(rows.obs_start.unique()) == [utc("2024-06-01 00:00"), utc("2024-06-01 01:00"),
                                               utc("2024-06-01 01:30")]       # 00:30 file missing
    p = rows[rows.obs_start == utc("2024-06-01 00:00")].set_index("imerg_pixel").rain_mm
    assert p["1833_964"] == 1.0                                             # 2 mm/hr for 30 min
    assert "1834_964" not in p.index                                        # fill value: no row, not zero
    assert (rows.obs_end - rows.obs_start == pd.Timedelta(minutes=30)).all()


def test_cell_rows_feed_the_antecedent_features(tmp_path):
    cells = pd.DataFrame({"cell_id": ["a"], "centroid_lat": [6.46], "centroid_lon": [3.37]})
    names = [name(s, day=f"2024060{d}") for d in (1, 2, 3, 4) for s in slots()]
    client = FakeClient(names, values=[[1.0, 1.0], [1.0, 1.0]])            # 0.5 mm per half-hour
    recs = [imerg.fetch_day(client, "imerg-early", date(2024, 6, d), SLAB, tmp_path, tmp_path / "m.jsonl")
            for d in (1, 2, 3, 4)]
    assert all(len(r["files"]) == 48 for r in recs)
    px = pd.concat([imerg.day_to_rows(r) for r in recs])
    rows = imerg.to_cells(px, imerg.cell_pixels(cells))
    f = rainfall_obs.antecedent_features(rows, utc("2024-06-04 12:00"), "imerg-early").set_index("cell_id")
    assert f.loc["a", "ante_rain_6h"] == pytest.approx(6.0)
    assert f.loc["a", "miss_ante_hours"] == 0
    assert f.loc["a", "max_available_at"] <= utc("2024-06-04 12:00")


def test_final_rain_for_holdout_days_is_locked(experiment, monkeypatch):
    from ground import pipeline
    from ground.evaluation.splits import HoldoutLocked

    monkeypatch.delenv("GROUND_HOLDOUT_UNLOCK", raising=False)
    with pytest.raises(HoldoutLocked):
        pipeline.step_rainfall(experiment, date(2026, 5, 1), date(2026, 5, 2), "imerg-final")


def test_rebuild_skips_rainfall_rather_than_building_half_a_file(experiment, tmp_path, monkeypatch):
    from ground import pipeline

    monkeypatch.setattr(pipeline, "DATA", tmp_path)
    why = pipeline.rainfall_ready(experiment, "imerg-early", date(2024, 6, 1), date(2024, 6, 2), offline=True)
    assert why == "offline; 0/7 days cached"
    for d in imerg.days(date(2024, 5, 28), date(2024, 6, 3)):
        p = imerg.cache_path(tmp_path / "raw" / "imerg", "imerg-early", d)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{}")
    assert pipeline.rainfall_ready(experiment, "imerg-early", date(2024, 6, 1), date(2024, 6, 2), offline=True) is None


# Exactly what NASA's cloud OPeNDAP server returned on 2026-12-06 (2024-06-05 15:00 UTC, dry half-hour).
CLOUD_ASCII = """Dataset: 3B-HHR-E.MS.MRG.3IMERG.20240605-S150000-E152959.0900.V07B.HDF5
/Grid/lat_bnds.lat, 6.45, 6.55

/Grid/precipitation.lon, 3.35, 3.45
/Grid/precipitation.precipitation[0][0], 0, 0
/Grid/precipitation.precipitation[0][1], 0, 0
"""


def test_cloud_opendap_ascii_is_parsed_and_its_grid_checked():
    p = imerg.parse_ascii(CLOUD_ASCII)
    assert p == {"precipitation": [[0.0, 0.0], [0.0, 0.0]], "lon": [3.35, 3.45], "lat": [6.45, 6.55]}
    imerg.check_grid(p, SLAB)


def test_cloud_url_names_the_granule_and_the_slab():
    u = imerg.cloud_data_url("imerg-early", name("150000"), SLAB)
    assert u.startswith("https://opendap.earthdata.nasa.gov/collections/C2723758340-GES_DISC/granules/GPM_3IMERGHHE.07%3A")
    assert u.endswith(".ascii?precipitation[0:1:0][1833:1:1834][964:1:965],lon[1833:1:1834],lat[964:1:965]")


def test_a_day_nasa_has_not_published_is_never_cached(tmp_path):
    client = FakeClient([])                      # every listing empty
    with pytest.raises(imerg.NotPublished):
        imerg.fetch_day(client, "imerg-final", DAY, SLAB, tmp_path, tmp_path / "m.jsonl")
    assert not list(tmp_path.rglob("*.json")) and not (tmp_path / "m.jsonl").exists()



class _Resp:
    def __init__(self, status, text="", url="https://opendap.earthdata.nasa.gov/x"):
        self.status_code, self.text, self.url, self.history = status, text, url, []

    def raise_for_status(self):
        pass


def test_an_expired_login_session_is_renewed_not_fatal():
    client = imerg.Client(("u", "p"), backoff=(0,))
    replies = iter([_Resp(401), _Resp(200, CLOUD_ASCII)])
    sessions = []

    class S:
        def get(self, url, timeout):
            return next(replies)

    def new_session():
        s = getattr(client._local, "s", None)
        if s is None:
            s = S()
            sessions.append(s)
            client._local.s = s
        return s

    client._session = new_session
    assert client.get("https://opendap.earthdata.nasa.gov/x") == CLOUD_ASCII
    assert len(sessions) == 2                        # a fresh session after the 401


def test_a_login_that_keeps_failing_still_stops_with_a_clear_message():
    client = imerg.Client(("u", "p"), backoff=(0,))

    class S:
        def get(self, url, timeout):
            return _Resp(401)

    client._session = lambda: S()
    with pytest.raises(imerg.EarthdataError, match="login failed"):
        client.get("https://opendap.earthdata.nasa.gov/x")
