"""Human names for the pilot cells, from OpenStreetMap neighbourhood points (D-037).

Residents don't know H3 ids, so the app, alarms and warning messages say "Akoka North" instead of
"88589c984bfffff". OSM has no neighbourhood boundaries in Lagos, only label points
(place=suburb|neighbourhood|quarter|town|...), so each cell takes the name of the nearest point:

  - the cell nearest a point gets the plain name ("Akoka");
  - other cells nearest the same point get a compass direction from it ("Akoka North-East");
  - two cells with the same name and direction get "(2)", "(3)" in order of distance;
  - a cell whose nearest point is more than `near_km` away is named by direction ("South-East of Akoka").

The result is a small reviewed table, configs/area_names.csv, that both the ML export and the API read.
Names are for orientation only; they are not official boundaries.
"""
from __future__ import annotations

import math
import unicodedata
from typing import Any, Dict, Iterable, List, Sequence, Tuple

import pandas as pd

PLACE_TYPES = ("suburb", "neighbourhood", "quarter", "locality", "village", "hamlet", "town")
COMPASS = ("North", "North-East", "East", "South-East", "South", "South-West", "West", "North-West")


def query(bbox: Tuple[float, float, float, float]) -> str:
    """Named OSM place points in a bbox (south, west, north, east)."""
    b = ",".join(f"{v:.5f}" for v in bbox)
    return (f'[out:json][timeout:90];(node["place"~"^({"|".join(PLACE_TYPES)})$"]["name"]({b}););'
            "out body;")


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = math.radians
    h = math.sin(r(lat2 - lat1) / 2) ** 2 + math.cos(r(lat1)) * math.cos(r(lat2)) * math.sin(r(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    """8-point compass direction from point 1 to point 2."""
    y = (lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    x = lat2 - lat1
    deg = (math.degrees(math.atan2(y, x)) + 360) % 360
    return COMPASS[int((deg + 22.5) // 45) % 8]


def display(name: str) -> str:
    """OSM Yoruba spellings use dot-below letters (Oworonṣoki); the English-language app uses the common
    spelling (Oworonshoki). Other accents are dropped too, since residents type names without them."""
    s = name.replace("ṣ", "sh").replace("Ṣ", "Sh")
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    return s.strip()


def places(elements: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out, seen = [], set()
    for e in elements:
        t = e.get("tags", {})
        if t.get("place") not in PLACE_TYPES or not t.get("name") or "lat" not in e:
            continue
        name = display(t.get("name:en") or t["name"])
        if name.lower() in seen:                    # OSM sometimes has two points for one name
            continue
        seen.add(name.lower())
        out.append({"name": name, "osm_id": e.get("id"), "place": t["place"], "lat": float(e["lat"]), "lon": float(e["lon"])})
    return out


def name_cells(cells: pd.DataFrame, pts: Sequence[Dict[str, Any]], near_km: float = 1.5) -> pd.DataFrame:
    """cells: cell_id, centroid_lat, centroid_lon. Returns cell_id, area_name, place, osm_id, distance_km."""
    if not pts:
        raise ValueError("no OSM place points to name the cells from")
    rows = []
    for c in cells.itertuples():
        d, p = min((km(c.centroid_lat, c.centroid_lon, q["lat"], q["lon"]), i) for i, q in enumerate(pts))
        rows.append({"cell_id": c.cell_id, "lat": c.centroid_lat, "lon": c.centroid_lon, "pi": p, "distance_km": d})
    df = pd.DataFrame(rows)
    names: Dict[str, str] = {}
    for pi, g in df.groupby("pi"):
        p = pts[pi]
        g = g.sort_values("distance_km")
        used: Dict[str, int] = {}
        for k, r in enumerate(g.itertuples()):
            way = bearing(p["lat"], p["lon"], r.lat, r.lon)
            if r.distance_km > near_km:
                n = f"{way} of {p['name']}"            # beyond the neighbourhood itself
            elif k == 0:
                n = p["name"]                          # the cell nearest the label point
            else:
                n = f"{p['name']} {way}"
            used[n] = used.get(n, 0) + 1
            names[r.cell_id] = n if used[n] == 1 else f"{n} ({used[n]})"
    df["area_name"] = df.cell_id.map(names)
    df["place"] = df.pi.map(lambda i: pts[i]["name"])
    df["osm_id"] = df.pi.map(lambda i: pts[i]["osm_id"])
    df["distance_km"] = df.distance_km.round(2)
    return df[["cell_id", "area_name", "place", "osm_id", "distance_km"]].sort_values("cell_id").reset_index(drop=True)


def load(path) -> Dict[str, str]:
    """cell_id -> area_name from configs/area_names.csv; empty when the file is missing."""
    try:
        t = pd.read_csv(path, dtype=str)
    except FileNotFoundError:
        return {}
    return dict(zip(t.cell_id, t.area_name))
