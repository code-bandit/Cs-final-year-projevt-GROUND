"""OpenStreetMap as it was on a given date, from the Overpass API (§5.2, D-015).

Overpass `[date:"..."]` returns the database state at that moment (history is kept since
2012-09), so the built-environment proxy can be dated before the hold-out instead of being a
present-day snapshot. One query per category; responses are cached by query and recorded in the
manifest. Overpass requires a User-Agent; a generic project name is sent, no personal contact.

Categories (one combined query per tile, split by tags afterwards):
  buildings  ways and multipolygon relations tagged building=*
  roads      highway=* of the drivable classes in experiment.yaml (built.road_width_m)
  parking    amenity=parking areas
  drains     waterway=drain|ditch|canal
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import requests

from ground.ingest import manifest

URL = "https://overpass-api.de/api/interpreter"
USER_AGENT = "ground-flood-research/0.1 (thesis pipeline)"
LICENCE = "ODbL 1.0 (© OpenStreetMap contributors)"
PROCESSING_VERSION = "osm-v1"
DRAIN_TYPES = ("drain", "ditch", "canal")


def _date(d: date) -> str:
    return f"{d:%Y-%m-%d}T00:00:00Z"


def query(snapshot: date, bbox: Tuple[float, float, float, float], road_classes: Sequence[str]) -> str:
    """One Overpass QL query for every category in a bbox = (south, west, north, east).
    Modest declared limits: the public server queues queries by their declared timeout and size."""
    if not road_classes:
        raise ValueError("road_classes is empty")
    b = ",".join(f"{v:.5f}" for v in bbox)
    roads = "|".join(road_classes)
    drains = "|".join(DRAIN_TYPES)
    return (
        f'[out:json][timeout:180][date:"{_date(snapshot)}"];('
        f'way["building"]({b});relation["building"]["type"="multipolygon"]({b});'
        f'way["highway"~"^({roads})$"]({b});'
        f'way["amenity"="parking"]({b});relation["amenity"="parking"]["type"="multipolygon"]({b});'
        f'way["waterway"~"^({drains})$"]({b});'
        ');out geom;'
    )


def split(els: List[Dict[str, Any]], road_classes: Sequence[str]) -> Dict[str, List[Dict[str, Any]]]:
    """Sort elements into categories by their tags (one element can be in several)."""
    out: Dict[str, List[Dict[str, Any]]] = {"buildings": [], "roads": [], "parking": [], "drains": []}
    rc = set(road_classes)
    for e in els:
        t = e.get("tags", {})
        if "building" in t:
            out["buildings"].append(e)
        if t.get("highway") in rc and e["type"] == "way":
            out["roads"].append(e)
        if t.get("amenity") == "parking":
            out["parking"].append(e)
        if t.get("waterway") in DRAIN_TYPES and e["type"] == "way":
            out["drains"].append(e)
    return out


def cache_file(q: str, cache_dir: Path) -> Path:
    return Path(cache_dir) / f"{manifest.sha256_bytes(q.encode())[:24]}.json"


def fetch(q: str, cache_dir: Path, manifest_path: Path, offline: bool = False,
          waits: Sequence[int] = (30, 60, 120, 240, 480, 900)) -> Dict[str, Any]:
    path = cache_file(q, cache_dir)
    if path.exists():
        return json.loads(path.read_text(encoding="utf8"))
    if offline:
        raise SystemExit(f"offline: OSM query not cached ({path.name})")
    for wait in (*waits, None):
        problem = None
        try:
            r = requests.post(URL, data={"data": q}, headers={"User-Agent": USER_AGENT}, timeout=(30, 400))
            body = r.content
            if r.status_code in (429, 502, 503, 504):
                problem = f"server busy ({r.status_code})"
            elif r.ok and not body.lstrip().startswith(b"{"):
                problem = "response is not JSON"
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError) as e:
            problem = type(e).__name__
        if problem is None:
            r.raise_for_status()
            break
        if wait is None:
            raise RuntimeError(f"Overpass: {problem}; giving up after {len(waits) + 1} tries. Run again later "
                               "(finished tiles are cached).")
        print(f"  Overpass: {problem}; retrying in {wait} s")
        time.sleep(wait)
    payload = json.loads(body)
    remark = payload.get("remark", "")
    if "error" in remark.lower() or "runtime" in remark.lower():
        raise RuntimeError(f"Overpass did not finish the query: {remark}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    manifest.append(manifest_path, manifest.ManifestRecord(
        provider="osm-overpass", query=q, retrieved_at=datetime.now(timezone.utc).isoformat(),
        licence=LICENCE, checksum_sha256=manifest.sha256_bytes(body),
        processing_version=PROCESSING_VERSION, path=str(path),
    ))
    return payload


def elements(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    return payload.get("elements", [])


def tiles(bbox: Tuple[float, float, float, float], n: int) -> List[Tuple[float, float, float, float]]:
    """Split (south, west, north, east) into n x n tiles, so each response stays small."""
    s, w, nn, e = bbox
    dy, dx = (nn - s) / n, (e - w) / n
    return [(s + i * dy, w + j * dx, s + (i + 1) * dy, w + (j + 1) * dx) for i in range(n) for j in range(n)]


def unique(els: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """An element crossing a tile edge comes back from both tiles, complete each time; keep one."""
    seen, out = set(), []
    for e in els:
        k = (e["type"], e["id"])
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out
