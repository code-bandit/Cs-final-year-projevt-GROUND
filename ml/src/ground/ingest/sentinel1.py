"""Sentinel-1 radar passes for the SAR negative basis (§6.2, D-026). Labels only, never a feature.

Source: Sentinel-1 RTC (radiometrically terrain-corrected gamma0) on Microsoft Planetary Computer,
searched by STAC and read as Cloud-Optimised GeoTIFFs. Reading needs a short-lived SAS token that
the token endpoint gives without an account.

  python -m ground.pipeline sar --start 2024-01-01 --end 2025-12-31

Per pass, the VV band is resampled onto one fixed 20 m UTM grid over the pilot, so every pass
lines up pixel for pixel. A pixel is water when VV < `sar.vv_water_db` (open water reflects the
radar away and looks dark). Water seen in most training-period passes is permanent (the lagoon,
canals); "new water" is water outside that mask.

Limits (D-026): radar sees flooding in open ground. In dense built-up areas, walls and flooded
streets bounce the signal back (double bounce), so flooded streets can look *brighter*, not darker.
A pass therefore gives a "no new water" vote only for cells with enough open land
(`sar.min_land_px`) and an impervious share at or below `sar.max_impervious_frac`. In other cells
the pass is recorded but not used.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from ground.ingest import manifest

STAC_SEARCH = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
TOKEN_URL = "https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel-1-rtc"
COLLECTION = "sentinel-1-rtc"
LICENCE = "Copernicus Sentinel data (free, full and open); RTC by Microsoft Planetary Computer, CC BY 4.0"
PROCESSING_VERSION = "sar-v1"
NODATA, DRY, WET = 255, 0, 1


@dataclass(frozen=True)
class Pass:
    item_id: str
    time: pd.Timestamp          # acquisition time, UTC
    orbit_state: str
    relative_orbit: int
    vv_href: str


def search(bbox: Tuple[float, float, float, float], start: str, end: str,
           post: Callable[..., Any]) -> List[Pass]:
    """Every RTC item over bbox (lon/lat) between start and end (ISO dates), oldest first."""
    body: Optional[Dict[str, Any]] = {"collections": [COLLECTION], "bbox": list(bbox),
                                      "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z", "limit": 100}
    out: Dict[str, Pass] = {}
    while body is not None:
        r = post(STAC_SEARCH, json=body, timeout=60)
        r.raise_for_status()
        page = r.json()
        for f in page.get("features", []):
            p = f["properties"]
            out[f["id"]] = Pass(f["id"], pd.Timestamp(p["datetime"]).tz_convert("UTC"),
                                str(p.get("sat:orbit_state", "")), int(p.get("sat:relative_orbit", -1)),
                                f["assets"]["vv"]["href"])
        nxt = [link for link in page.get("links", []) if link.get("rel") == "next"]
        body = nxt[0].get("body") if nxt else None
    return sorted(out.values(), key=lambda q: q.time)


def token(get: Callable[..., Any]) -> str:
    r = get(TOKEN_URL, timeout=30)
    r.raise_for_status()
    return r.json()["token"]


def to_db(gamma0: np.ndarray) -> np.ndarray:
    """Linear gamma0 power to dB; zero, negative or missing values become NaN."""
    g = np.asarray(gamma0, dtype="float64")
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(np.isfinite(g) & (g > 0), 10 * np.log10(g), np.nan)


def water_mask(db: np.ndarray, threshold_db: float) -> np.ndarray:
    """uint8: 1 water, 0 not water, 255 no data."""
    m = np.full(db.shape, NODATA, dtype="uint8")
    ok = np.isfinite(db)
    m[ok] = (db[ok] < threshold_db).astype("uint8")
    return m


def permanent_water(masks: Sequence[np.ndarray], share: float = 0.5, min_obs: int = 5) -> np.ndarray:
    """Water in at least `share` of the passes that observed the pixel. Pixels observed fewer than
    `min_obs` times count as permanent, so they never produce "new water"."""
    stack = np.stack(masks)
    seen = (stack != NODATA).sum(axis=0)
    wet = (stack == WET).sum(axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        frac = np.where(seen > 0, wet / np.maximum(seen, 1), 1.0)
    return (frac >= share) | (seen < min_obs)


def cell_stats(mask: np.ndarray, permanent: np.ndarray, pix_cells: np.ndarray) -> pd.DataFrame:
    """Per cell: valid pixels, land pixels (valid, not permanent water), new-water pixels and share."""
    inside = pix_cells != ""
    valid = inside & (mask != NODATA)
    land = valid & ~permanent
    new = land & (mask == WET)
    df = pd.DataFrame({"cell_id": pix_cells[inside], "valid": valid[inside], "land": land[inside],
                       "new": new[inside]})
    g = df.groupby("cell_id")[["valid", "land", "new"]].sum().astype(int)
    g.columns = ["n_valid", "n_land", "n_new_water"]
    g["new_water_frac"] = (g.n_new_water / g.n_land.where(g.n_land > 0)).astype(float)
    return g.reset_index()


def usable(stats: pd.DataFrame, impervious: pd.Series, min_land_px: int, max_impervious: float) -> pd.Series:
    """Cells where a pass can vote: enough open land seen, and not too built up (double bounce)."""
    imp = stats.cell_id.map(impervious)
    return (stats.n_land >= min_land_px) & imp.notna() & (imp <= max_impervious)


def new_water(stats: pd.DataFrame, min_frac: float, min_px: int) -> pd.Series:
    return (stats.new_water_frac >= min_frac) & (stats.n_new_water >= min_px)


class Cache:
    """One compressed water mask per pass, plus a manifest line when it is first made."""

    def __init__(self, root: Path, manifest_path: Path):
        self.root, self.manifest_path = Path(root), Path(manifest_path)
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, item_id: str) -> Path:
        return self.root / f"{item_id}.npz"

    def load(self, item_id: str) -> Optional[np.ndarray]:
        p = self.path(item_id)
        return np.load(p)["mask"] if p.exists() else None

    def save(self, p: Pass, mask: np.ndarray, grid: Dict[str, Any]) -> None:
        path = self.path(p.item_id)
        np.savez_compressed(path, mask=mask)
        manifest.append(self.manifest_path, manifest.ManifestRecord(
            provider="microsoft-planetary-computer", query=json.dumps({"item": p.item_id, "asset": "vv", **grid}),
            retrieved_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), licence=LICENCE,
            checksum_sha256=manifest.sha256_file(path), processing_version=PROCESSING_VERSION, path=str(path)))


def read_vv_db(href: str, crs: str, transform: Any, width: int, height: int) -> np.ndarray:
    """VV resampled (bilinear) onto the fixed pilot grid, in dB."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT

    env = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2")
    with rasterio.Env(**env), rasterio.open(href) as src:
        with WarpedVRT(src, crs=crs, transform=transform, width=width, height=height,
                       resampling=Resampling.bilinear, src_nodata=src.nodata, nodata=np.nan,
                       dtype="float32") as vrt:
            return to_db(vrt.read(1))
