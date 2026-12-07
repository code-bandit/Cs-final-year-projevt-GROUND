"""GPM IMERG V07 half-hourly rain from NASA GES DISC, subset by OPeNDAP (§5.2, D-014).

Products (checked 2026-11-11 against the public GES DISC catalog):
  imerg-early  GPM_3IMERGHHE.07  3B-HHR-E.MS.MRG.3IMERG.<YYYYMMDD>-S<hhmmss>-E<hhmmss>.<mmmm>.V07B.HDF5
  imerg-late   GPM_3IMERGHHL.07  3B-HHR-L...
  imerg-final  GPM_3IMERGHH.07   3B-HHR...

Each file covers 30 minutes. `precipitation` is [time=1][lon=3600][lat=1800] in mm/hr on a 0.1°
grid with cell centres at -179.95 + 0.1 i (lon) and -89.95 + 0.1 j (lat); fill value -9999.9.
Only the few pixels over the pilot are requested (DAP2 ASCII), with their lon/lat so the grid
assumption is checked on every file.

The catalog pages are public; data requests need a NASA Earthdata login (EARTHDATA_USERNAME and
EARTHDATA_PASSWORD, from the environment, ml/../.env, or ~/.netrc). The account must have the
"NASA GESDISC DATA ARCHIVE" application approved.

Caching: one JSON per product and UTC day, written only once every file listed for that day has
been fetched, so an interrupted pull resumes where it stopped and re-runs don't re-download.
Timing rules (latency, which product may be a feature) live in rainfall_obs.py.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

import pandas as pd
import requests

from ground.ingest import manifest

BASE = "https://gpm1.gesdisc.eosdis.nasa.gov/opendap/GPM_L3"
DATA_BASE = "https://gpm1.gesdisc.eosdis.nasa.gov/data/GPM_L3"
# NASA Earthdata Cloud copy of the same collections (checked 2026-12-06, when gpm1 refused connections):
# file lists from CMR (public), pixel subsets from the cloud OPeNDAP server (Earthdata login).
CMR_GRANULES = "https://cmr.earthdata.nasa.gov/search/granules.json"
CLOUD_OPENDAP = "https://opendap.earthdata.nasa.gov/collections/{cid}/granules/{short}%3A{name}"
COLLECTIONS: Dict[str, str] = {
    "imerg-early": "C2723758340-GES_DISC",
    "imerg-late": "C2723754845-GES_DISC",
    "imerg-final": "C2723754847-GES_DISC",
}
AUTH_HOST = "urs.earthdata.nasa.gov"
LICENCE = "NASA open data (GES DISC); cite Huffman et al., GPM IMERG V07"
PROCESSING_VERSION = "imerg-v1"
FILL = -9999.9
STEP = 0.1

DATASETS: Dict[str, Tuple[str, str]] = {
    "imerg-early": ("GPM_3IMERGHHE.07", "3B-HHR-E"),
    "imerg-late": ("GPM_3IMERGHHL.07", "3B-HHR-L"),
    "imerg-final": ("GPM_3IMERGHH.07", "3B-HHR"),
}

_NAME = re.compile(
    r"(?P<prefix>3B-HHR(?:-[EL])?)\.MS\.MRG\.3IMERG\.(?P<day>\d{8})-S(?P<s>\d{6})-E\d{6}\.\d{4}\.(?P<ver>V\w+?)\.HDF5"
)


class EarthdataError(RuntimeError):
    pass


class NotPublished(EarthdataError):
    """No file is listed for the day: not published yet, or every listing failed. Not cached."""


# ---------------------------------------------------------------- grid


def lon_index(lon: float) -> int:
    return int(math.floor((lon + 180.0) / STEP + 1e-9))


def lat_index(lat: float) -> int:
    return int(math.floor((lat + 90.0) / STEP + 1e-9))


def pixel_centre(i: int, j: int) -> Tuple[float, float]:
    return round(-179.95 + STEP * i, 2), round(-89.95 + STEP * j, 2)


def pixel_id(i: int, j: int) -> str:
    return f"{i}_{j}"


def slab_for(lats: Sequence[float], lons: Sequence[float]) -> Dict[str, int]:
    """Smallest block of pixels containing every point."""
    i = [lon_index(x) for x in lons]
    j = [lat_index(y) for y in lats]
    return {"i0": min(i), "i1": max(i), "j0": min(j), "j1": max(j)}


def cell_pixels(cells: pd.DataFrame) -> pd.DataFrame:
    """Each cell takes the IMERG pixel containing its centroid. Cells are ~0.7 km across and pixels
    ~11 km, so area weighting would change almost nothing; the pixel is kept so analyses can see
    how few distinct rain series there are."""
    out = cells[["cell_id"]].copy()
    out["i"] = [lon_index(x) for x in cells.centroid_lon]
    out["j"] = [lat_index(y) for y in cells.centroid_lat]
    out["imerg_pixel"] = [pixel_id(i, j) for i, j in zip(out.i, out.j)]
    return out


# ---------------------------------------------------------------- catalog and URLs


def day_dir_url(product: str, day: date) -> str:
    ds, _ = DATASETS[product]
    return f"{BASE}/{ds}/{day:%Y}/{day.timetuple().tm_yday:03d}"


def data_listing_url(product: str, day: date) -> str:
    """The plain HTTPS directory listing of the same files (public). Used when the OPeNDAP catalog
    page comes back empty, as it did on 2026-12-06 while the files themselves still answered."""
    ds, _ = DATASETS[product]
    return f"{DATA_BASE}/{ds}/{day:%Y}/{day.timetuple().tm_yday:03d}/"


def parse_catalog(html: str, product: str, day: date) -> List[Dict[str, str]]:
    """Files for one product and day, one per half-hour slot. If a slot appears in several
    versions (e.g. V07A and V07B), the latest version wins."""
    _, prefix = DATASETS[product]
    best: Dict[str, Dict[str, str]] = {}
    for m in _NAME.finditer(html):
        if m.group("prefix") != prefix or m.group("day") != f"{day:%Y%m%d}":
            continue
        slot = m.group("s")
        cur = best.get(slot)
        if cur is None or m.group("ver") > cur["version"]:
            best[slot] = {"name": m.group(0), "slot": slot, "version": m.group("ver")}
    return [best[k] for k in sorted(best)]


def slot_start(day: date, slot: str) -> pd.Timestamp:
    return pd.Timestamp(datetime(day.year, day.month, day.day, int(slot[:2]), int(slot[2:4]), int(slot[4:]),
                                 tzinfo=timezone.utc))


def _constraint(slab: Dict[str, int]) -> str:
    i = f"[{slab['i0']}:1:{slab['i1']}]"
    j = f"[{slab['j0']}:1:{slab['j1']}]"
    return f"precipitation[0:1:0]{i}{j},lon{i},lat{j}"


def cloud_data_url(product: str, name: str, slab: Dict[str, int]) -> str:
    ds, _ = DATASETS[product]
    return CLOUD_OPENDAP.format(cid=COLLECTIONS[product], short=ds, name=name) + ".ascii?" + _constraint(slab)


def cmr_listing(client: "Client", product: str, day: date) -> str:
    """Granule titles for one UTC day from NASA's CMR search (public, no login)."""
    ds, _ = DATASETS[product]
    url = (f"{CMR_GRANULES}?collection_concept_id={COLLECTIONS[product]}&page_size=100"
           f"&temporal={day:%Y-%m-%d}T00:00:00Z,{day:%Y-%m-%d}T23:59:59Z")
    text = client.get_public(url) or "{}"
    return " ".join(e.get("title", "") for e in json.loads(text).get("feed", {}).get("entry", []))


def data_url(product: str, day: date, name: str, slab: Dict[str, int]) -> str:
    i = f"[{slab['i0']}:1:{slab['i1']}]"
    j = f"[{slab['j0']}:1:{slab['j1']}]"
    return f"{day_dir_url(product, day)}/{name}.ascii?precipitation[0:1:0]{i}{j},lon{i},lat{j}"


# ---------------------------------------------------------------- DAP2 ASCII


def parse_ascii(text: str) -> Dict[str, List]:
    """Parse a DAP2 ASCII response for precipitation[1][ni][nj], lon[ni], lat[nj].

    Data lines look like `precipitation[0][1], 0.5, 0` (the last dimension runs along the line)
    and `lon, 3.35, 3.45`; lines without a comma (declarations, separators) are skipped.
    Returns {"precipitation": [[...nj] * ni], "lon": [...], "lat": [...]}."""
    if "Dataset" not in text and "precipitation" not in text:
        raise EarthdataError("response is not DAP2 ASCII (an Earthdata login page?)")
    body = text.split("-" * 10, 1)[-1]
    rows: Dict[Tuple[int, ...], List[float]] = {}
    lon: List[float] = []
    lat: List[float] = []
    for line in body.splitlines():
        if "," not in line:
            continue
        key, rest = line.split(",", 1)
        key = key.strip()
        values = [float(v) for v in rest.split(",") if v.strip()]
        name = re.sub(r"\[.*", "", key).split(".")[-1]
        idx = tuple(int(x) for x in re.findall(r"\[(\d+)\]", key))
        if name in ("precipitation", "") and idx:
            rows[idx] = values
        elif name == "lon":
            lon = values
        elif name == "lat":
            lat = values
    if not rows or not lon or not lat:
        raise EarthdataError("DAP2 ASCII response is missing precipitation, lon or lat")
    # Keys are [time][lon] (or just [lon] in some servers); keep the lon index.
    precip = [rows[k] for k in sorted(rows, key=lambda k: k[-1])]
    if len(precip) != len(lon) or any(len(r) != len(lat) for r in precip):
        raise EarthdataError(f"unexpected shape: {len(precip)}x{len(precip[0])} for {len(lon)} lon, {len(lat)} lat")
    return {"precipitation": precip, "lon": lon, "lat": lat}


def check_grid(parsed: Dict[str, List], slab: Dict[str, int]) -> None:
    """Fail loudly if the pixel centres are not where the index arithmetic says."""
    want_lon = [pixel_centre(i, 0)[0] for i in range(slab["i0"], slab["i1"] + 1)]
    want_lat = [pixel_centre(0, j)[1] for j in range(slab["j0"], slab["j1"] + 1)]
    for got, want, axis in ((parsed["lon"], want_lon, "lon"), (parsed["lat"], want_lat, "lat")):
        if len(got) != len(want) or any(abs(g - w) > 1e-3 for g, w in zip(got, want)):
            raise EarthdataError(f"IMERG {axis} centres {got} != expected {want}; grid assumption broken")


# ---------------------------------------------------------------- HTTP


class EarthdataSession(requests.Session):
    """Keeps the Authorization header across the redirect to the Earthdata login host only, the
    pattern NASA documents for scripted access. After the first login, cookies carry the session."""

    def rebuild_auth(self, prepared_request, response):
        headers = prepared_request.headers
        if "Authorization" in headers:
            orig = urlparse(response.request.url).hostname
            new = urlparse(prepared_request.url).hostname
            if orig != new and AUTH_HOST not in (orig, new):
                del headers["Authorization"]


def read_dotenv(path: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip("'\"")
    return out


def credentials(dotenv: Optional[Path] = None) -> Optional[Tuple[str, str]]:
    """Environment first, then .env; None means fall back to ~/.netrc (requests reads it)."""
    env = read_dotenv(dotenv) if dotenv else {}
    user = os.environ.get("EARTHDATA_USERNAME") or env.get("EARTHDATA_USERNAME")
    pwd = os.environ.get("EARTHDATA_PASSWORD") or env.get("EARTHDATA_PASSWORD")
    return (user, pwd) if user and pwd else None


class Client:
    def __init__(self, auth: Optional[Tuple[str, str]], timeout: float = 120, retries: int = 5,
                 backoff: Sequence[float] = (2, 10, 30, 60)):
        self.auth, self.timeout, self.retries, self.backoff = auth, timeout, retries, tuple(backoff)
        self._local = threading.local()

    def _session(self) -> requests.Session:
        s = getattr(self._local, "s", None)
        if s is None:
            s = EarthdataSession()
            if self.auth:
                s.auth = self.auth
            self._local.s = s
        return s

    def get_public(self, url: str) -> Optional[str]:
        """No login sent (CMR and the public listings don't need one)."""
        last: Optional[Exception] = None
        for attempt in range(self.retries):
            if attempt:
                time.sleep(self.backoff[min(attempt - 1, len(self.backoff) - 1)])
            try:
                r = requests.get(url, timeout=self.timeout)
            except requests.RequestException as e:
                last = e
                continue
            if r.status_code >= 500 or r.status_code == 429:
                last = requests.HTTPError(f"{r.status_code} for {url}")
                continue
            r.raise_for_status()
            return r.text
        raise EarthdataError(f"giving up on {url}: {last}")

    def get(self, url: str, allow_404: bool = False) -> Optional[str]:
        last: Optional[Exception] = None
        auth_resets = 0
        for attempt in range(self.retries):
            if attempt:
                time.sleep(self.backoff[min(attempt - 1, len(self.backoff) - 1)])
            try:
                r = self._session().get(url, timeout=self.timeout)
            except requests.RequestException as e:          # network blip: wait, retry
                last = e
                continue
            if r.status_code == 404 and allow_404:
                return None
            if any("error=access_denied" in h.headers.get("Location", "") for h in r.history):
                raise EarthdataError(
                    "Earthdata accepted the login but denied access to GES DISC: approve the "
                    "'NASA GESDISC DATA ARCHIVE' application at urs.earthdata.nasa.gov "
                    "(Applications > Authorized Apps > Approve More Applications), then run again"
                )
            if r.status_code in (401, 403) or urlparse(r.url).hostname == AUTH_HOST:
                # Earthdata sessions expire (first seen after about an hour of downloading on
                # 2026-12-06): start a fresh session and sign in again before giving up.
                if auth_resets < 2:
                    auth_resets += 1
                    self._local.s = None
                    last = requests.HTTPError(f"{r.status_code}: login session refused, signing in again")
                    continue
                raise EarthdataError(
                    "Earthdata login failed: set EARTHDATA_USERNAME/EARTHDATA_PASSWORD in ground/.env "
                    "and approve the 'NASA GESDISC DATA ARCHIVE' application in your Earthdata profile"
                )
            if r.status_code >= 500 or r.status_code == 429:
                last = requests.HTTPError(f"{r.status_code} for {url}")
                continue
            r.raise_for_status()
            return r.text
        raise EarthdataError(f"giving up on {url}: {last}")


# ---------------------------------------------------------------- download


def cache_path(cache_dir: Path, product: str, day: date) -> Path:
    return Path(cache_dir) / product / f"{day:%Y}" / f"{day:%Y%m%d}.json"


def fetch_day(
    client: Client, product: str, day: date, slab: Dict[str, int], cache_dir: Path, manifest_path: Path,
    workers: int = 4, source: str = "cloud",
) -> Dict:
    """All half-hour files of one UTC day for the slab. Cached; missing files are recorded as such."""
    path = cache_path(cache_dir, product, day)
    if path.exists():
        cached = json.loads(path.read_text(encoding="utf8"))
        if cached["slab"] == slab:
            return cached

    # File list: CMR first (public and fast), then the gpm1 OPeNDAP catalog and HTTPS listing.
    files, catalog_url = [], ""
    for name, fetch in (("cmr", lambda: cmr_listing(client, product, day)),
                        ("opendap", lambda: client.get(f"{day_dir_url(product, day)}/contents.html", allow_404=True)),
                        ("https", lambda: client.get(data_listing_url(product, day), allow_404=True))):
        try:
            files = parse_catalog(fetch() or "", product, day)
        except EarthdataError:
            files = []
        if files:
            catalog_url = name
            break
    if not files:
        # Never cache an empty day: either the server failed or NASA hasn't published it yet
        # (Final runs months behind); both should be retried later, not remembered as empty.
        raise NotPublished(f"no {product} files listed for {day}")

    def one(f: Dict[str, str]) -> Dict:
        url = cloud_data_url(product, f["name"], slab) if source == "cloud" else data_url(product, day, f["name"], slab)
        text = client.get(url, allow_404=True)
        if text is None:
            return {**f, "status": "missing", "precipitation": None}
        parsed = parse_ascii(text)
        check_grid(parsed, slab)
        precip = [[None if v <= FILL + 1 else v for v in row] for row in parsed["precipitation"]]
        return {**f, "status": "ok", "precipitation": precip}

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(one, files))

    record = {
        "product": product, "day": day.isoformat(), "slab": slab,
        "retrieved_at": datetime.now(timezone.utc).isoformat(), "files": results,
        "source": source, "listing": catalog_url,
    }
    body = json.dumps(record, sort_keys=True).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    manifest.append(manifest_path, manifest.ManifestRecord(
        provider=f"nasa-gesdisc-{product}",
        query=(f"{CLOUD_OPENDAP.format(cid=COLLECTIONS[product], short=DATASETS[product][0], name='<file>')}"
               if source == "cloud" else f"{day_dir_url(product, day)}/<file>")
              + f".ascii?{_constraint(slab)} (day {day}, {len(results)} files listed via {catalog_url})",
        retrieved_at=record["retrieved_at"], licence=LICENCE,
        checksum_sha256=manifest.sha256_bytes(body), processing_version=PROCESSING_VERSION, path=str(path),
    ))
    return record


def day_to_rows(record: Dict) -> pd.DataFrame:
    """Pixel-level rows: imerg_pixel, obs_start, obs_end, rain_mm, product, product_version.
    Half-hour rates (mm/hr) become depths (mm); missing files and fill values give no row, so they
    count as unobserved time downstream, never as zero rain."""
    day = date.fromisoformat(record["day"])
    s = record["slab"]
    rows = []
    for f in record["files"]:
        if f["status"] != "ok":
            continue
        start = slot_start(day, f["slot"])
        for a, i in enumerate(range(s["i0"], s["i1"] + 1)):
            for b, j in enumerate(range(s["j0"], s["j1"] + 1)):
                v = f["precipitation"][a][b]
                if v is None:
                    continue
                rows.append((pixel_id(i, j), start, v * 0.5, f["version"]))
    df = pd.DataFrame(rows, columns=["imerg_pixel", "obs_start", "rain_mm", "product_version"])
    df["obs_start"] = pd.to_datetime(df.obs_start, utc=True)
    df["obs_end"] = df.obs_start + pd.Timedelta(minutes=30)
    df["product"] = record["product"]
    df["retrieved_at"] = pd.Timestamp(record["retrieved_at"])
    return df[["imerg_pixel", "obs_start", "obs_end", "rain_mm", "product", "product_version", "retrieved_at"]]


def to_cells(pixel_rows: pd.DataFrame, pixels: pd.DataFrame) -> pd.DataFrame:
    """Expand pixel rows to the cells each pixel covers (the frame rainfall_obs.py expects)."""
    out = pixels[["cell_id", "imerg_pixel"]].merge(pixel_rows, on="imerg_pixel", how="inner")
    return out.sort_values(["cell_id", "obs_start"]).reset_index(drop=True)


def days(start: date, end: date) -> Iterable[date]:
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)
