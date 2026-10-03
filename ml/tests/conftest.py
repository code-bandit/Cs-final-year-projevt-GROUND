from pathlib import Path

import pandas as pd
import pytest

from ground.config import load_experiment

CONFIGS = Path(__file__).resolve().parents[2] / "configs"


def utc(s: str) -> pd.Timestamp:
    return pd.Timestamp(s, tz="UTC")


@pytest.fixture(scope="session")
def experiment():
    return load_experiment(CONFIGS / "experiment.yaml")
