import h3
import pandas as pd

from conftest import utc
from ground.ingest import evidence

PERIOD = (utc("2024-01-19"), utc("2025-08-01"))
LAT, LON = 6.5095, 3.3790          # a point in Yaba used only for the test
CELL = h3.latlng_to_cell(LAT, LON, 8)


def row(**over):
    r = dict(source_type="news", source_name="Outlet", source_group="outlet-1", url="https://example.org/a",
             published_at="2024-06-10T09:30+01:00", event_start="2024-06-10T06:00+01:00", event_end="",
             time_precision="hour", place_text="Herbert Macaulay Way", lat=str(LAT), lon=str(LON),
             location_precision="street", severity="2", quality="medium", notes="")
    r.update(over)
    return r


def run(*rows):
    return evidence.check(pd.DataFrame(list(rows)), [CELL], 8, PERIOD, "sheet.csv")


def test_valid_row_gets_a_cell_and_utc_times():
    ok, problems = run(row())
    assert problems == []
    assert ok.cell_id.item() == CELL
    assert ok.event_start.item() == utc("2024-06-10 05:00")


def test_district_precision_is_kept_without_a_cell():
    ok, problems = run(row(location_precision="district"))
    assert problems == [] and ok.cell_id.isna().all()


def test_problems_name_the_spreadsheet_row():
    ok, problems = run(row(), row(severity="4", event_start="2024-06-10T06:00"), row(lat=str(LON), lon=str(LAT)))
    assert len(ok) == 1
    assert any(p.startswith("sheet.csv row 3") and "timezone" in p for p in problems)
    assert any(p.startswith("sheet.csv row 4") and "outside the pilot" in p for p in problems)


def test_holdout_period_evidence_is_refused():
    _, problems = run(row(event_start="2026-06-01T08:00+01:00", published_at="2026-06-01T10:00+01:00"))
    assert any("outside the collection period" in p for p in problems)


def test_missing_columns_are_reported():
    _, problems = evidence.check(pd.DataFrame([{"url": "x"}]), [CELL], 8, PERIOD, "bad.csv")
    assert problems and "missing columns" in problems[0]
