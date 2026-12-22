import pathlib
import copy

import pytest
import yaml

from conftest import CONFIGS
from ground.config import ConfigError, load_study_area, parse_experiment


@pytest.fixture
def raw():
    with open(CONFIGS / "experiment.yaml", encoding="utf8") as fh:
        return yaml.safe_load(fh)


def test_repo_config_is_valid(experiment):
    assert experiment.window_hours == 24
    assert experiment.issue_hour_utc == 12
    assert experiment.feature_rain_product == "imerg-early"
    # frozen 2026-12-22 (D-039): frozen only together with the pinned model hashes
    pinned = pathlib.Path(__file__).resolve().parents[2] / "reports" / "holdout_artifacts.json"
    assert experiment.splits.frozen == pinned.exists()


@pytest.mark.parametrize(
    "path,value,message",
    [
        (("forecast", "allow_stitched_in_primary"), True, "stitched"),
        (("forecast", "live_uses_training_rule"), False, "live inference"),
        (("rainfall_obs", "feature_product"), "imerg-final", "IMERG Final"),
        (("evaluation", "random_row_split_allowed"), True, "random row"),
        (("target", "window_hours"), 48, "24-hour"),
    ],
)
def test_contract_violations_are_rejected(raw, path, value, message):
    bad = copy.deepcopy(raw)
    bad[path[0]][path[1]] = value
    with pytest.raises(ConfigError, match=message):
        parse_experiment(bad)


def test_split_gap_too_small_is_rejected(raw):
    bad = copy.deepcopy(raw)
    bad["splits"]["development"] = ["2025-08-03", "2025-12-31"]  # only 2 days after train ends
    with pytest.raises(ConfigError, match="gap between train and development"):
        parse_experiment(bad)


def test_best_match_is_rejected(raw):
    bad = copy.deepcopy(raw)
    bad["forecast"]["models"] = ["best_match"]
    with pytest.raises(ConfigError, match="best_match"):
        parse_experiment(bad)


def test_cv_blocks_must_be_coarser_than_the_grid(raw):
    bad = copy.deepcopy(raw)
    bad["study"]["grid"]["cv_block_resolution"] = bad["study"]["grid"]["resolution"]
    with pytest.raises(ConfigError, match="cv_block_resolution"):
        parse_experiment(bad)


def test_pilot_study_area_points_at_the_boundary_file():
    area = load_study_area(CONFIGS / "study_area.yaml")
    assert area.boundary_geojson is not None and area.boundary_geojson.exists()
