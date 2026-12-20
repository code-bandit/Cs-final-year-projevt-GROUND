import json

import numpy as np
import pandas as pd
import pytest

from conftest import utc
from ground.models.calibrate import Calibrator
from ground.models.conformal import MondrianConformal
from ground.predict import run as job

T = utc("2026-12-07 12:00")


class Stub:
    """A model with fixed scores per cell."""

    def __init__(self, scores, features=("wx_fc_rain_window_sum",)):
        self.scores, self.features = scores, list(features)

    def predict_proba(self, df):
        return np.array([self.scores[c] for c in df.cell_id])


def day(cells=("a", "b", "c", "d"), miss=None):
    df = pd.DataFrame({"cell_id": list(cells), "issue_time": T, "max_available_at": T - pd.Timedelta(hours=10),
                       "miss_fc_hours": 0.0, "miss_heat_hours": 0.0, "miss_ante_hours": 72.0})
    for c, h in (miss or {}).items():
        df.loc[df.cell_id == c, "miss_fc_hours"] = h
    return df


def bundle(q1=0.5, q0=0.5):
    cp = MondrianConformal(0.10)
    cp.q, cp.n = {1: q1, 0: q0}, {1: 50, 0: 500}
    return {"calibrator": Calibrator("none"), "conformal": cp}


def fresh(age=10.0, required=("forecast",)):
    return {"forecast": job.Freshness(age, 36, "forecast" in required)}


def test_categories_follow_the_conformal_set():
    out = job.predict_day(day(), Stub({"a": 0.95, "b": 0.5, "c": 0.05, "d": 0.6}), bundle(), fresh()).set_index("cell_id")
    assert out.loc["a", "risk_category"] == "high" and out.loc["a", "conformal_set"] == [1]
    assert out.loc["b", "risk_category"] == "review" and out.loc["b", "conformal_set"] == [0, 1]
    assert out.loc["c", "risk_category"] == "low" and out.loc["c", "conformal_set"] == [0]


def test_an_empty_set_is_review_and_flagged():
    out = job.predict_day(day(("a",)), Stub({"a": 0.5}), bundle(q1=0.2, q0=0.2), fresh()).iloc[0]
    assert out.risk_category == "review" and out.empty_set and out.conformal_set == []


def test_incomplete_inputs_are_never_high():
    out = job.predict_day(day(miss={"a": 3}), Stub({"a": 0.99, "b": 0.99, "c": 0.1, "d": 0.1}), bundle(), fresh())
    a = out.set_index("cell_id").loc["a"]
    assert a.risk_category == "insufficient_data" and a.conformal_set is None and np.isnan(a.probability)
    assert out.set_index("cell_id").loc["b", "risk_category"] == "high"


def test_a_stale_required_source_makes_every_cell_insufficient():
    out = job.predict_day(day(), Stub({c: 0.99 for c in "abcd"}), bundle(), fresh(age=48))
    assert (out.risk_category == "insufficient_data").all()


def test_without_conformal_sets_no_cell_gets_a_firm_category():
    out = job.predict_day(day(), Stub({c: 0.99 for c in "abcd"}), None, fresh())
    assert (out.risk_category == "review").all() and out.conformal_set.isna().all()


def test_required_sources_follow_the_models_features():
    assert job.required_sources(["wx_fc_rain_window_sum", "phy_hand_p10"]) == ["forecast"]
    assert job.required_sources(["wx_fc_rain_window_sum", "ante_rain_24h"]) == ["forecast", "imerg-early"]


def test_freshness_ages_and_statuses():
    f = job.freshness(day(), T, {"forecast": 36, "imerg-early": 12}, ["forecast", "imerg-early"],
                      ante_available_at=T - pd.Timedelta(hours=20))
    assert f["forecast"].age_hours == 10 and f["forecast"].status == "ok"
    assert f["imerg-early"].status == "stale"
    missing = job.freshness(day(), T, {"imerg-early": 12}, ["imerg-early"])
    assert missing["imerg-early"].status == "missing"


def test_model_version_changes_with_the_model_file(tmp_path):
    p = tmp_path / "m.joblib"
    p.write_bytes(b"one")
    v1 = job.model_version(p, "stack", "wx-v2")
    p.write_bytes(b"two")
    assert v1.startswith("stack-wx-v2-") and job.model_version(p, "stack", "wx-v2") != v1


def test_run_file_matches_the_api_contract(tmp_path):
    preds = job.predict_day(day(), Stub({"a": 0.95, "b": 0.5, "c": 0.05, "d": 0.6}), bundle(), fresh())
    payload = job.run_file(T, 24, "stack-wx-v2-abc", "wx-v2", "g", preds, fresh(), ["a", "b", "c", "d"])
    job.write(tmp_path / "run.json", payload)
    back = json.loads((tmp_path / "run.json").read_text())
    # Field names read by backend/Ground.Api/Domain/ImportService.cs
    assert set(back) == {"hazard", "issue_time", "window_start", "window_end", "model_version", "feature_version",
                         "freshness", "cells", "predictions", "labels"}
    assert set(back["cells"][0]) == {"cell_id", "grid_version", "area_name"}
    assert set(back["predictions"][0]) == {"cell_id", "score", "probability", "conformal_set", "empty_set",
                                           "risk_category", "drivers", "data_freshness"}
    assert pd.Timestamp(back["window_end"]) - pd.Timestamp(back["window_start"]) == pd.Timedelta(hours=24)
    assert back["window_start"] == back["issue_time"]
    assert back["hazard"] == "flood"
