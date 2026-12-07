"""Find coordinates for place names in flood reports, from the cached OpenStreetMap data.

Collectors read a report ("water up to the knees on Herbert Macaulay Way by Yaba bus stop") and
need lat, lon and a location precision for the evidence sheet (docs/evidence_collection.md).
This looks the names up in OSM for the pilot area, so nobody has to eyeball a web map:

  python -m ground.pipeline place "Herbert Macaulay Way" --near "Yaba bus stop"

Kinds and the precision they suggest:
  stop / landmark   a named bus stop, school, market, hospital, ...   -> exact
  street            a named road; one row per cell it crosses           -> street
  neighbourhood     an OSM place=suburb|neighbourhood|quarter|...       -> neighbourhood

A street crosses several cells, so a street alone does not say which cell flooded. Give --near
with a second place from the report (a bus stop, a junction, a neighbourhood) and the rows are
ranked by distance to it. Neighbourhood points are OSM's label point, not a boundary; when a
report names only a neighbourhood that spans several cells, prefer `district` unless the text
points to one part of it.
"""
from __future__ import annotations

import difflib
import math
import re
from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import h3
import pandas as pd

PLACE_TYPES = ("suburb", "neighbourhood", "quarter", "locality", "village", "hamlet")
LANDMARK_AMENITIES = ("university", "college", "school", "hospital", "marketplace", "bus_station",
                      "place_of_worship", "police", "fire_station", "fuel", "bank")
PRECISION = {"stop": "exact", "landmark": "exact", "street": "street", "neighbourhood": "neighbourhood"}
ABBREVIATIONS = {"st": "street", "rd": "road", "ave": "avenue", "av": "avenue", "cres": "crescent",
                 "cl": "close", "expy": "expressway", "hwy": "highway", "mkt": "market", "jn": "junction",
                 "jnct": "junction", "b/stop": "bus stop", "busstop": "bus stop", "mohammed": "muhammed",
                 "mohammad": "muhammed", "somolu": "shomolu", "oworonsoki": "oworonshoki"}


def query(snapshot: date, bbox: Tuple[float, float, float, float]) -> str:
    """Named places, bus stops and landmarks in a bbox (south, west, north, east), as on `snapshot`."""
    b = ",".join(f"{v:.5f}" for v in bbox)
    amen = "|".join(LANDMARK_AMENITIES)
    return (
        f'[out:json][timeout:90][date:"{snapshot:%Y-%m-%d}T00:00:00Z"];('
        f'node["place"~"^({"|".join(PLACE_TYPES)})$"]["name"]({b});'
        f'node["highway"="bus_stop"]["name"]({b});'
        f'node["public_transport"="platform"]["name"]({b});'
        f'nwr["amenity"~"^({amen})$"]["name"]({b});'
        ');out center;'
    )


def normalise(name: str) -> str:
    s = name.lower().replace("’", "'").replace("-", " ")
    s = re.sub(r"[^\w/' ]", " ", s)
    words = [ABBREVIATIONS.get(w, w) for w in s.split()]
    return " ".join(" ".join(words).split())


def _point(e: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    if "lat" in e and "lon" in e:
        return float(e["lat"]), float(e["lon"])
    if "center" in e:
        return float(e["center"]["lat"]), float(e["center"]["lon"])
    g = e.get("geometry")
    if g:
        return (sum(p["lat"] for p in g) / len(g), sum(p["lon"] for p in g) / len(g))
    return None


def gazetteer(streets: Iterable[Dict[str, Any]], pois: Iterable[Dict[str, Any]], cells: Sequence[str],
              resolution: int) -> pd.DataFrame:
    """One row per named thing per pilot cell. Columns: name, norm, kind, precision, lat, lon, cell_id."""
    cellset = set(cells)
    rows: List[Dict[str, Any]] = []

    # Streets: OSM splits a road into many ways; keep, per (name, cell), the vertex nearest the cell centre.
    best: Dict[Tuple[str, str], Tuple[float, float, float, str]] = {}
    for e in streets:
        name = e.get("tags", {}).get("name")
        if not name or "geometry" not in e:
            continue
        for p in e["geometry"]:
            c = h3.latlng_to_cell(p["lat"], p["lon"], resolution)
            if c not in cellset:
                continue
            clat, clon = h3.cell_to_latlng(c)
            d = (p["lat"] - clat) ** 2 + (p["lon"] - clon) ** 2
            k = (normalise(name), c)
            if k not in best or d < best[k][0]:
                best[k] = (d, p["lat"], p["lon"], name)
    for (norm, c), (_, lat, lon, name) in best.items():
        rows.append({"name": name, "norm": norm, "kind": "street", "lat": lat, "lon": lon, "cell_id": c})

    for e in pois:
        t = e.get("tags", {})
        name, pt = t.get("name"), _point(e)
        if not name or pt is None:
            continue
        c = h3.latlng_to_cell(pt[0], pt[1], resolution)
        if c not in cellset:
            continue
        if t.get("place") in PLACE_TYPES:
            kind = "neighbourhood"
        elif t.get("highway") == "bus_stop" or t.get("public_transport") == "platform":
            kind = "stop"
        else:
            kind = "landmark"
        rows.append({"name": name, "norm": normalise(name), "kind": kind, "lat": pt[0], "lon": pt[1], "cell_id": c})

    g = pd.DataFrame(rows, columns=["name", "norm", "kind", "lat", "lon", "cell_id"])
    g["precision"] = g.kind.map(PRECISION)
    return g.drop_duplicates(["norm", "kind", "cell_id"]).reset_index(drop=True)


def score(q: str, norm: str) -> float:
    """1.0 for the same normalised name; otherwise string similarity, with credit when one name
    contains the other ("yaba" in "yaba bus stop")."""
    if q == norm:
        return 1.0
    s = difflib.SequenceMatcher(None, q, norm).ratio()
    if re.search(rf"\b{re.escape(q)}\b", norm) or re.search(rf"\b{re.escape(norm)}\b", q):
        s = max(s, 0.85)
    return s


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 12742 * math.asin(math.sqrt(a))


def lookup(g: pd.DataFrame, name: str, near: Optional[str] = None, min_score: float = 0.75,
           limit: int = 10) -> pd.DataFrame:
    """Matches for `name`, best first. With `near`, rows are ranked by distance (km) to the best
    match for that second name, which picks the stretch of a long street."""
    q = normalise(name)
    hits = g.assign(score=[score(q, n) for n in g.norm])
    hits = hits[hits.score >= min_score]
    if near:
        anchor = lookup(g, near, min_score=min_score, limit=1)
        if len(anchor):
            a = anchor.iloc[0]
            hits = hits.assign(near_km=[round(km(a.lat, a.lon, r.lat, r.lon), 2) for r in hits.itertuples()])
            return hits.sort_values(["near_km", "score"], ascending=[True, False]).head(limit).reset_index(drop=True)
    return hits.sort_values(["score", "kind"], ascending=[False, True]).head(limit).reset_index(drop=True)
