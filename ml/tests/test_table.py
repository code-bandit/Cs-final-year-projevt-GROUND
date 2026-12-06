import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from conftest import utc
from ground.features import table

CONFIGS = Path(__file__).resolve().parents[2] / "configs"


def toy():
    issues = [utc("2024-06-01 12:00"), utc("2024-06-02 12:00")]
    feats = pd.DataFrame([{"cell_id": c, "issue_time": t, "window_start": t, "window_end": t + pd.Timedelta(hours=24),
                           "split": "train", "max_available_at": t - pd.Timedelta(hours=3),
                           "fc_max_lead_offset_days": 2.0, "feature_version": "wx-v2",
                           **{f.name: 1.0 for f in table.SPEC if f.group in ("wx", "miss") and f.name not in
                              ("miss_ante_hours", "src_age_hours")}}
                          for c in ("a", "b") for t in issues])
    cells = pd.DataFrame({"cell_id": ["a", "b"], "cv_block": ["k1", "k2"], "grid_version": "g"})
    terrain = pd.DataFrame({"cell_id": ["a", "b"], "dem_product": "fabdem", "n_pixels": 600,
                            **{f.name: [0.1, 0.2] for f in table.SPEC if f.group == "phy"}})
    built = pd.DataFrame({"cell_id": ["a", "b"], "osm_snapshot": "2026-03-31", "n_buildings": 5,
                          **{f.name: [0.3, 0.4] for f in table.SPEC if f.group == "built"}})
    return feats, cells, terrain, built


def test_spec_names_are_unique_and_never_keys_or_audit_columns():
    assert len(set(table.FEATURES)) == len(table.FEATURES)
    assert not set(table.FEATURES) & set(table.KEYS + table.AUDIT)


def test_monotone_directions_follow_the_handbook_and_chapter_three():
    m = {f.name: f.monotone for f in table.SPEC}
    for name in ("wx_fc_rain_window_sum", "ante_rain_24h", "phy_low_hand_frac", "built_impervious_frac"):
        assert m[name]["flood"] == 1, name
    for name in ("phy_hand_p10", "phy_slope_mean"):
        assert m[name]["flood"] == -1, name
    for name in ("wx_fc_twb_max_window", "wx_fc_tmax_window"):
        assert m[name]["heat"] == 1, name
    assert m["built_drain_km_per_km2"] == {"flood": 0, "heat": 0}       # D-015: sparse mapping, no constraint


def test_table_has_exactly_the_spec_columns_in_order():
    df = table.build(*toy())
    assert list(df.columns) == table.KEYS + table.FEATURES + table.AUDIT
    assert len(df) == 4 and df.cv_block.notna().all()


def test_without_imerg_antecedent_rain_is_missing_not_zero():
    df = table.build(*toy())
    assert df.ante_rain_24h.isna().all() and (df.miss_ante_hours == 72).all()
    assert (df.src_age_hours == 3).all()


def test_antecedent_rain_joins_and_moves_the_timing_check():
    feats, cells, terrain, built = toy()
    ante = feats[["cell_id", "issue_time"]].assign(
        ante_rain_6h=1.0, ante_rain_24h=2.0, ante_rain_72h=3.0, miss_ante_hours=0.0,
        max_available_at=lambda d: d.issue_time - pd.Timedelta(hours=1))
    df = table.build(feats, cells, terrain, built, ante, "imerg-early")
    assert (df.ante_rain_72h == 3).all() and (df.src_age_hours == 1).all()
    assert (df.ante_product == "imerg-early").all()


def test_a_static_group_missing_a_cell_is_an_error():
    feats, cells, terrain, built = toy()
    with pytest.raises(ValueError, match="terrain has no row"):
        table.build(feats, cells, terrain[terrain.cell_id == "a"], built)


def test_committed_feature_spec_matches_the_code():
    from ground.pipeline import FEATURE_VERSION

    committed = (CONFIGS / "feature_spec.json").read_text(encoding="utf8")
    assert committed == table.spec_json(FEATURE_VERSION), "regenerate with `python -m ground.pipeline table`"
    spec = json.loads(committed)
    assert len(spec["monotone_constraints"]["flood"]) == len(spec["order"])
