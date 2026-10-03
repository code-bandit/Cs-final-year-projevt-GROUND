from dataclasses import replace

import pandas as pd
import pytest

from conftest import utc
from ground.evaluation import splits
from ground.timeutil import issue_times, window_for


def windows(start, end, hour=12):
    rows = [window_for(t) for t in issue_times(pd.Timestamp(start).date(), pd.Timestamp(end).date(), hour)]
    return pd.DataFrame(rows, columns=["window_start", "window_end"])


def test_windows_crossing_a_boundary_or_in_a_gap_belong_to_no_split(experiment):
    df = windows("2025-07-29", "2025-08-09")
    got = dict(zip(df.window_start.dt.strftime("%m-%d"), splits.assign(df, experiment.splits)))
    assert got["07-30"] == "train"            # ends 07-31 12:00
    assert got["07-31"] is None               # ends 08-01 12:00, crosses the train end
    assert got["08-04"] is None               # gap
    assert got["08-08"] == "development"


def test_train_cutoff(experiment):
    assert splits.train_cutoff(experiment.splits) == utc("2025-08-01")


def test_holdout_is_locked_by_default(experiment, monkeypatch):
    monkeypatch.delenv(splits.HOLDOUT_ENV, raising=False)
    df = windows("2026-05-01", "2026-05-03")
    with pytest.raises(splits.HoldoutLocked) as e:
        splits.select(df, "holdout", experiment.splits, allow_holdout=True)
    assert "frozen" in str(e.value) and splits.HOLDOUT_ENV in str(e.value)


def test_holdout_opens_only_when_all_three_switches_agree(experiment, monkeypatch):
    frozen = replace(experiment.splits, frozen=True)
    df = windows("2026-05-01", "2026-05-03")
    monkeypatch.setenv(splits.HOLDOUT_ENV, splits.HOLDOUT_PHRASE)
    with pytest.raises(splits.HoldoutLocked):
        splits.select(df, "holdout", frozen, allow_holdout=False)
    assert len(splits.select(df, "holdout", frozen, allow_holdout=True)) == 3
