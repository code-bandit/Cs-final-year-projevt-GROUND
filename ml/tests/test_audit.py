import json

import numpy as np
import pandas as pd

from conftest import utc
from ground.ingest import audit, manifest


def fc_rows(values, cell="c1", model="m1"):
    t = pd.date_range("2024-06-01", periods=len(values), freq="h", tz="UTC")
    return pd.DataFrame({"cell_id": cell, "model": model, "variable": "precipitation", "valid_time": t,
                         "lead_offset_days": 1, "value": values})


def features(n_days=3, split="train", late=False):
    t = pd.date_range("2024-06-01 12:00", periods=n_days, freq="D", tz="UTC")
    df = pd.DataFrame({"cell_id": "c1", "issue_time": t, "window_start": t, "window_end": t + pd.Timedelta(hours=24),
                       "wx_fc_rain_window_sum": [0.0, 6.0, 20.0][:n_days], "miss_fc_hours": 0.0,
                       "fc_max_lead_offset_days": 2.0, "n_fc_models": 3, "split": split,
                       "max_available_at": t - pd.Timedelta(hours=1)})
    if late:
        df.loc[0, "max_available_at"] = df.loc[0, "issue_time"] + pd.Timedelta(hours=1)
    return df


def test_overlapping_downloads_are_duplicates_and_disagreements_are_conflicts():
    same = pd.concat([fc_rows([1.0, 2.0]), fc_rows([1.0, 2.0])])
    s = audit.forecast_audit(same)["summary"].iloc[0]
    assert s.duplicate_rows == 2 and s.conflicting_keys == 0 and s.unique_rows == 2
    differ = pd.concat([fc_rows([1.0, 2.0]), fc_rows([1.0, 5.0])])
    assert audit.forecast_audit(differ)["summary"].iloc[0].conflicting_keys == 1


def test_first_non_null_and_null_share():
    pm = audit.forecast_audit(fc_rows([np.nan, np.nan, 1.0, 1.0]))["per_model"].iloc[0]
    assert pm.null_share == 0.5 and pm.first_non_null == utc("2024-06-01 02:00")


def test_late_inputs_are_flagged_as_leakage(experiment):
    a = audit.Audit(generated_at="now", sections={"features": audit.features_audit(features(late=True), experiment)})
    assert any(f.startswith("LEAKAGE") for f in audit.flags_for(a))
    a.sections["features"] = audit.features_audit(features(), experiment)
    assert not any(f.startswith("LEAKAGE") for f in audit.flags_for(a))


def test_windows_with_a_missing_model_are_counted(experiment):
    df = features()
    df.loc[1, "n_fc_models"] = 2
    assert audit.features_audit(df, experiment)["summary"].iloc[0].windows_missing_a_model == 1


def test_without_evidence_or_final_rain_nothing_can_be_labelled(experiment):
    ev = audit.evidence_audit(None, experiment)
    lab = audit.label_readiness(features(), ev, final_rain_present=False).set_index("split").loc["train"]
    assert lab.cell_windows == 3 and lab.evidence_cell_days == 0 and lab.max_known_share == 0
    assert "no" in lab.negative_basis_available


def test_evidence_is_counted_by_the_period_it_happened_in(experiment):
    ev = pd.DataFrame({"event_start": ["2024-06-01T10:00+01:00", "2024-06-01T15:00+01:00", "2025-09-01T10:00+01:00"],
                       "cell_id": ["c1", "c1", None], "severity": [2, 3, 2], "source_group": ["a", "b", "c"]})
    t = audit.evidence_audit(ev, experiment).set_index("split")
    assert t.loc["train", "items"] == 2 and t.loc["train", "distinct_cell_days"] == 1
    assert t.loc["development", "items"] == 1 and t.loc["development", "assigned_to_cell"] == 0


def test_manifest_problems_are_found(tmp_path):
    good, changed = tmp_path / "a.json", tmp_path / "b.json"
    good.write_text("x"), changed.write_text("y")
    recs = pd.DataFrame([
        {"provider": "p", "path": str(good), "checksum_sha256": manifest.sha256_file(good),
         "retrieved_at": "2026-10-29T00:00", "licence": "L"},
        {"provider": "p", "path": str(changed), "checksum_sha256": "0" * 64, "retrieved_at": "2026-10-29T00:00",
         "licence": "L"},
        {"provider": "p", "path": str(tmp_path / "gone.json"), "checksum_sha256": "0" * 64,
         "retrieved_at": "2026-10-30T00:00", "licence": "L"},
    ])
    m = audit.manifest_audit(recs).iloc[0]
    assert m.missing_files == 1 and m.checksum_mismatch == 1
    (tmp_path / "stray.tif").write_text("z")
    assert audit.unrecorded_files(tmp_path, recs) == ["stray.tif"]


def test_report_renders_with_nothing_on_disk(tmp_path, experiment):
    a = audit.build(tmp_path, experiment)
    text = audit.render(a, experiment)
    assert "not downloaded" in text and "no flood evidence" in text
    assert json.dumps(a.flags)
