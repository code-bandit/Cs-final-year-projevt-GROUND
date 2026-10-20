"""Terrain features on synthetic DEMs with known answers."""
import math

import h3
import numpy as np
import pandas as pd
import pytest
import rasterio
from rasterio.transform import from_origin

from ground.features import terrain
from ground.ingest import dem

RES = 1 / 3600          # 1 arc-second, like GLO-30 and FABDEM
LAT0, LON0 = 6.53, 3.37


def write_dem(path, z):
    t = from_origin(LON0, LAT0, RES, RES)
    with rasterio.open(path, "w", driver="GTiff", height=z.shape[0], width=z.shape[1], count=1,
                       dtype="float32", crs="EPSG:4326", transform=t, nodata=terrain.NODATA) as dst:
        dst.write(z.astype("float32"), 1)
    return path


@pytest.fixture
def valley(tmp_path):
    """V-shaped valley along the centre column, also tilting down towards the bottom row.
    Each side pixel drains sideways, so a side strip collects at most 40 pixels (~0.04 km²); a
    0.1 km² stream threshold leaves only the centre column as a stream."""
    n = 81
    dx, dy = terrain.pixel_size_m(from_origin(LON0, LAT0, RES, RES), LAT0)
    cols, rows = np.meshgrid(np.arange(n), np.arange(n))
    z = 0.05 * np.abs(cols - n // 2) * dx + 0.01 * (n - 1 - rows) * dy + 1.0
    return write_dem(tmp_path / "valley.tif", z), z


def test_hand_is_zero_in_the_valley_and_grows_up_the_sides(valley):
    path, z = valley
    r = terrain.compute(path, terrain.TerrainConfig(stream_threshold_km2=0.1))
    mid = r.hand.shape[1] // 2
    row = r.hand.shape[0] * 3 // 4                     # away from the edges
    assert r.hand[row, mid] < 0.5
    side = r.hand[row, mid: mid + 30]
    assert side[-1] > side[5] > side[0]
    # Height above the valley floor along a cross-section: 0.05 m per metre across.
    dx, _ = terrain.pixel_size_m(r.transform, LAT0)
    assert side[20] == pytest.approx(0.05 * 20 * dx, rel=0.25)


def test_slope_of_the_valley_sides(valley):
    path, _ = valley
    r = terrain.compute(path, terrain.TerrainConfig(stream_threshold_km2=0.1))
    expected = math.degrees(math.atan(math.hypot(0.05, 0.01)))
    assert np.nanmedian(r.slope_deg[10:-10, 5:30]) == pytest.approx(expected, rel=0.02)
    assert np.isfinite(r.twi[10:-10, 10:-10]).all()


def test_cell_features_from_pixels():
    c1, c2 = "c1", "c2"
    px = pd.DataFrame({
        "cell_id": [c1] * 4 + [c2] * 4,
        "elev": [0.0, 0.0, 2.0, 3.0, 5.0, 6.0, 7.0, terrain.NODATA],
        "hand": [0.0, 0.2, 0.5, 2.0, 3.0, 4.0, 6.0, 0.0],
        "slope_deg": [0.1] * 8,
        "twi": [10.0] * 8,
    })
    f = terrain.cell_features(px, terrain.TerrainConfig(hand_low_m=1.0)).set_index("cell_id")
    assert f.loc[c1, "phy_low_hand_frac"] == 0.75
    assert f.loc[c1, "phy_water_frac"] == 0.5
    assert f.loc[c2, "n_pixels"] == 3                 # nodata pixel dropped
    assert f.loc[c2, "phy_low_hand_frac"] == 0.0


def test_pixels_are_assigned_to_the_cell_containing_their_centre(valley):
    path, _ = valley
    r = terrain.compute(path, terrain.TerrainConfig(stream_threshold_km2=0.1))
    centre = h3.latlng_to_cell(LAT0 - 40 * RES, LON0 + 40 * RES, 9)
    px = terrain.pixel_cells(r, 9, [centre])
    assert len(px) > 50 and (px.cell_id == centre).all()
    lat = LAT0 - (px.row + 0.5) * RES
    lon = LON0 + (px.col + 0.5) * RES
    assert all(h3.latlng_to_cell(a, b, 9) == centre for a, b in zip(lat, lon))


def test_tile_names():
    assert dem.cop30_name(6, 3) == "Copernicus_DSM_COG_10_N06_00_E003_00_DEM"
    assert dem.fabdem_names(6, 3) == ("N00E000-N10E010_FABDEM_V1-2.zip", "N06E003_FABDEM_V1-2.tif")
    assert dem.fabdem_names(-1, -2) == ("S10W010-N00E000_FABDEM_V1-2.zip", "S01W002_FABDEM_V1-2.tif")
    assert dem.tiles_for_bounds(3.3, 6.4, 3.5, 6.6) == [(6, 3)]
    assert dem.tiles_for_bounds(2.9, 6.9, 3.1, 7.1) == [(6, 2), (6, 3), (7, 2), (7, 3)]
