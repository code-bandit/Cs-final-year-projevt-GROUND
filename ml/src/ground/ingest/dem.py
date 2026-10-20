"""Digital elevation tiles (§5.2, D-013).

fabdem  FABDEM V1-2: Copernicus GLO-30 with buildings and forests removed (Hawker et al., 2022).
        1 arc-second tiles inside 10° x 10° zips; one tile is extracted with HTTP range requests.
        Licence CC BY-NC-SA 4.0 (non-commercial; share-alike).
cop30   Copernicus GLO-30 DSM from the AWS open-data bucket. A surface model: includes buildings
        and trees, so in dense urban areas it overstates ground elevation. Kept as a sensitivity check.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Tuple

import requests

from ground.ingest import manifest

COP30_URL = "https://copernicus-dem-30m.s3.amazonaws.com/{name}/{name}.tif"
FABDEM_ZIP_URL = "https://data.bris.ac.uk/datasets/s5hqmjcdj8yo2ibzi9b4ew3sn/{zip}"
LICENCE = {
    "fabdem": "CC BY-NC-SA 4.0 (FABDEM V1-2, University of Bristol)",
    "cop30": "Copernicus DEM licence (free, with attribution: produced using Copernicus WorldDEM-30)",
}


def _hemi(v: int, pos: str, neg: str, width: int) -> str:
    return f"{pos if v >= 0 else neg}{abs(v):0{width}d}"


def tiles_for_bounds(min_lon: float, min_lat: float, max_lon: float, max_lat: float) -> List[Tuple[int, int]]:
    """South-west corners (lat, lon) of the 1° tiles covering the bounds."""
    return [
        (lat, lon)
        for lat in range(math.floor(min_lat), math.floor(max_lat) + 1)
        for lon in range(math.floor(min_lon), math.floor(max_lon) + 1)
    ]


def cop30_name(lat: int, lon: int) -> str:
    return f"Copernicus_DSM_COG_10_{_hemi(lat, 'N', 'S', 2)}_00_{_hemi(lon, 'E', 'W', 3)}_00_DEM"


def fabdem_names(lat: int, lon: int) -> Tuple[str, str]:
    """(zip name, tile name). Zips cover 10° x 10° blocks named by their corners."""
    lat0, lon0 = 10 * math.floor(lat / 10), 10 * math.floor(lon / 10)
    z = (f"{_hemi(lat0, 'N', 'S', 2)}{_hemi(lon0, 'E', 'W', 3)}-"
         f"{_hemi(lat0 + 10, 'N', 'S', 2)}{_hemi(lon0 + 10, 'E', 'W', 3)}_FABDEM_V1-2.zip")
    tile = f"{_hemi(lat, 'N', 'S', 2)}{_hemi(lon, 'E', 'W', 3)}_FABDEM_V1-2.tif"
    return z, tile


def download_tile(product: str, lat: int, lon: int, dest_dir: Path, manifest_path: Path,
                  offline: bool = False) -> Path:
    """Download one tile if it isn't already on disk. Returns its path."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    if offline:
        name = cop30_name(lat, lon) + ".tif" if product == "cop30" else fabdem_names(lat, lon)[1]
        if not (dest_dir / name).exists():
            raise SystemExit(f"offline: DEM tile {name} is not on disk")
        return dest_dir / name
    if product == "cop30":
        name = cop30_name(lat, lon)
        path, url = dest_dir / f"{name}.tif", COP30_URL.format(name=name)
        if path.exists():
            return path
        resp = requests.get(url, timeout=600)
        resp.raise_for_status()
        path.write_bytes(resp.content)
    elif product == "fabdem":
        from remotezip import RemoteZip

        zname, tile = fabdem_names(lat, lon)
        path, url = dest_dir / tile, FABDEM_ZIP_URL.format(zip=zname)
        if path.exists():
            return path
        with RemoteZip(url) as z:
            if tile not in z.namelist():
                raise FileNotFoundError(f"{tile} not in {zname} (ocean-only tiles are not published)")
            path.write_bytes(z.read(tile))
        url = f"{url}#{tile}"
    else:
        raise ValueError(f"unknown DEM product {product!r}")

    manifest.append(manifest_path, manifest.ManifestRecord(
        provider=product, query=url, retrieved_at=datetime.now(timezone.utc).isoformat(),
        licence=LICENCE[product], checksum_sha256=manifest.sha256_file(path),
        processing_version="dem-v1", path=str(path),
    ))
    return path
