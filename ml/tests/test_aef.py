from datetime import date

import numpy as np
import pandas as pd
import pytest

from ground.ingest import aef
from ground.ingest.rainfall_obs import combine_label_rain

PUB = {2022: date(2025, 7, 30), 2023: date(2025, 7, 30), 2024: date(2025, 7, 30), 2025: date(2026, 12, 14)}


def test_dequantise_follows_the_dataset_formula_and_masks_nodata():
    v = aef.dequantise(np.array([127, -127, 0, -128], dtype="int8"))
    assert v[0] == pytest.approx((127 / 127.5) ** 2) and v[1] == pytest.approx(-(127 / 127.5) ** 2)
    assert v[2] == 0 and np.isnan(v[3])


def test_cell_means_are_unit_vectors_and_skip_nodata_pixels():
    raw = np.zeros((64, 1, 3), dtype="int8")
    raw[0, 0, :] = [127, 127, -128]
    raw[1, 0, :] = [0, 90, 0]
    pix = np.array([["a", "a", "a"]], dtype=object)
    m = aef.cell_means(raw, pix).set_index("cell_id")
    assert m.loc["a", "n_pixels"] == 2                                  # the -128 pixel is dropped
    vec = m.loc["a", aef.COLUMNS].to_numpy(dtype=float)
    assert np.linalg.norm(vec) == pytest.approx(1.0) and vec[0] > vec[1] > 0
    with pytest.raises(ValueError):
        aef.cell_means(raw[:10], pix)


def test_layer_for_applies_the_lag_and_publication_dates():
    t24, t26 = pd.Timestamp("2024-07-02 12:00", tz="UTC"), pd.Timestamp("2026-06-01 12:00", tz="UTC")
    assert aef.layer_for(t24, PUB, lag_years=1, require_published=True) is None    # dataset not out yet
    assert aef.layer_for(t24, PUB, lag_years=2, require_published=False) == 2022
    assert aef.layer_for(t26, PUB, lag_years=1, require_published=True) == 2024    # 2025 not published by then
    assert aef.layer_for(t26, PUB, lag_years=2, require_published=True) == 2024
    assert aef.layer_for(t26, PUB, lag_years=2, require_published=False) == 2024   # never the issue year


def test_attach_fits_components_on_training_layers_only():
    rng = np.random.default_rng(0)
    rows = []
    for y in (2022, 2023, 2024):
        for c in "abcdef":
            v = rng.normal(size=64)
            rows.append({"cell_id": c, "year": y, **dict(zip(aef.COLUMNS, v / np.linalg.norm(v)))})
    emb = pd.DataFrame(rows)
    table = pd.DataFrame({"cell_id": ["a", "b"], "issue_time": [pd.Timestamp("2024-07-02 12:00", tz="UTC"),
                                                                 pd.Timestamp("2026-06-01 12:00", tz="UTC")]})
    out = aef.attach(table, emb, PUB, lag_years=2, require_published=False, n_components=3, fit_years=[2022, 2023])
    assert out.emb_year.tolist() == [2022, 2024] and {"emb_pc1", "emb_pc3"} <= set(out.columns)
    changed = emb.copy()
    changed.loc[changed.year == 2024, aef.COLUMNS] *= -1                  # later layer must not move the fit
    again = aef.attach(table, changed, PUB, 2, False, 3, [2022, 2023])
    assert again.emb_pc1.iloc[0] == pytest.approx(out.emb_pc1.iloc[0])


def test_tiles_pick_one_covering_tile_per_year_and_https_links():
    idx = pd.DataFrame({"year": [2023, 2024], "path": ["s3://us-west-2.opendata.source.coop/tge-labs/aef/v1/x.tiff"] * 2,
                        "wgs84_west": 3.0, "wgs84_east": 3.74, "wgs84_south": 5.93, "wgs84_north": 6.67})
    t = aef.tiles(idx, (3.36, 6.47, 3.41, 6.56), [2023, 2024])
    assert len(t) == 2 and aef.https(t.path.iloc[0]).startswith("https://data.source.coop/tge-labs/")
    with pytest.raises(SystemExit):
        aef.tiles(idx, (3.36, 6.47, 3.41, 6.56), [2021])


def test_label_rain_prefers_final_and_records_the_fallback():
    w = pd.Timestamp("2025-10-01 12:00", tz="UTC")
    final = pd.DataFrame({"cell_id": ["a", "b"], "window_start": w, "rain_mm": [3.0, np.nan]})
    late = pd.DataFrame({"cell_id": ["a", "b"], "window_start": w, "rain_mm": [9.0, 2.0]})
    out = combine_label_rain([("imerg-final", final), ("imerg-late", late)]).set_index("cell_id")
    assert out.loc["a"].tolist() == [w, 3.0, "imerg-final"] and out.loc["b"].tolist() == [w, 2.0, "imerg-late"]
    assert combine_label_rain([]).empty


def test_config_refuses_same_year_embeddings_and_other_fallbacks():
    from pathlib import Path

    import yaml

    from ground.config import ConfigError, parse_experiment

    raw = yaml.safe_load((Path(__file__).parents[2] / "configs" / "experiment.yaml").read_text())
    parse_experiment(raw)
    bad = dict(raw, embeddings=dict(raw["embeddings"], lag_years=0))
    with pytest.raises(ConfigError, match="lag_years"):
        parse_experiment(bad)
    bad = dict(raw, rainfall_obs=dict(raw["rainfall_obs"], label_fallback_product="imerg-early"))
    with pytest.raises(ConfigError, match="Late"):
        parse_experiment(bad)
