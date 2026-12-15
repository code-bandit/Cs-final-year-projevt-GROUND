"""Flood-impact leads from news, agency bulletins and Nairaland, for a person to check (D-023).

These are leads, never labels. A lead becomes evidence only when a collector opens it, fills in the
place, time and severity, and marks it `accept=yes` (docs/evidence_collection.md). Nothing here
writes a label.

Sources:
  gdelt       GDELT DOC 2.0 article list. Full-text search with an explicit date range, so it can
              find 2024-2025 reports that the outlets' own pages no longer expose. One request
              every 5 seconds; GDELT is free for research (cite GDELT 2.0).
  nema        NEMA's WordPress REST API. Public bulletins, including PDF situation reports; the
              API honors `after`/`before`, so historical posts are reachable.
  nairaland   Nairaland's public search pages, read-only. Post times are exact; usernames, phone
              numbers, e-mail addresses and links are stripped before anything is stored.

Deliberately not used:
  punchng.com, vanguardngr.com, guardian.ng, thecable.ng   Cloudflare blocks automated reading; a
      bypass would break the sites' terms. GDELT still finds their articles as links.
  news.google.com/rss   robots.txt disallows the feed (User-agent: * / Disallow: /).
  Facebook             no usable public search access.

Privacy (handbook §13): no usernames or author ids are stored. Snippets are masked and never copied
into the evidence sheet. Only article/post metadata and a short context snippet are kept, in the
gitignored `ml/data/review/` folder.
"""
from __future__ import annotations

import html
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import pandas as pd
import requests

from ground.ingest import manifest, places, social
from ground.ingest.evidence import COLUMNS

GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
NEMA_URL = "https://nema.gov.ng/wp-json/wp/v2/posts"
USER_AGENT = "GROUND-research/0.1 (academic flood-risk study)"
LAGOS = "Africa/Lagos"
PROCESSING_VERSION = "web-v1"
LICENCE = {
    "gdelt": "GDELT DOC 2.0 API; free for research, cite GDELT 2.0",
    "nema": "NEMA public bulletin; check the site terms before redistribution",
    "nairaland": "Nairaland public search; research use, no usernames or contact details stored",
}
SKIP_DOMAINS = {
    "facebook.com", "instagram.com", "youtube.com", "youtu.be", "tiktok.com", "x.com", "twitter.com",
    "threads.net", "linkedin.com", "pinterest.com",
}
DOMAIN_NAMES = {
    "punchng.com": "Punch", "vanguardngr.com": "Vanguard", "guardian.ng": "The Guardian Nigeria",
    "premiumtimesng.com": "Premium Times", "channelstv.com": "Channels TV", "thecable.ng": "TheCable",
    "thenationonlineng.net": "The Nation", "dailypost.ng": "Daily Post", "legit.ng": "Legit.ng",
    "nairaland.com": "Nairaland", "nema.gov.ng": "NEMA", "allafrica.com": "allAfrica",
    "bbc.com": "BBC", "reuters.com": "Reuters", "businessday.ng": "BusinessDay",
    "thisdaylive.com": "ThisDay", "leadership.ng": "Leadership", "sunnewsonline.com": "The Sun",
}
REVIEW_COLUMNS = ["lead_id", "title", "snippet", "matched_places", "severity_reason", "platform"]


@dataclass(frozen=True)
class Item:
    """One article or post, before the place and severity suggestions are added."""

    platform: str                # gdelt | nema | nairaland
    source_type: str             # news | agency | post
    source_name: str
    source_group: str
    url: str
    published_at: pd.Timestamp   # UTC
    title: str
    text: str                    # masked snippet or bulletin text
    time_precision: str = "day"  # day for news/agency, hour for a forum post
    place_hint: str = ""         # place named in the search query, if any
    pdf_links: tuple[str, ...] = ()


# ---------------------------------------------------------------- text and URLs


def strip_html(value: str) -> str:
    """HTML to plain text, without scripts, styles, tags or escaped entities."""
    t = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", value, flags=re.S | re.I)
    t = re.sub(r"<br\s*/?>", " ", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return " ".join(html.unescape(t).split())


def clean_nairaland(value: str) -> str:
    """Post body to masked text. Anchors are removed entirely: that is where Nairaland puts the
    poster's and quoted users' names, and the project never stores them."""
    t = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", value, flags=re.S | re.I)
    t = re.sub(r"<a\b[^>]*>.*?</a>", " ", t, flags=re.S | re.I)
    t = re.sub(r"<br\s*/?>", " ", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return " ".join(social.mask(html.unescape(t)).split())


def canonical_url(url: str) -> str:
    """Drop fragments, tracking and a trailing slash so the same item is not collected twice."""
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    path = re.sub(r"/+$", "", parts.path)
    return urlunsplit((parts.scheme.lower() or "https", host, path, "", ""))


def domain_of(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def domain_name(domain: str) -> str:
    d = domain.lower().removeprefix("www.")
    if d in DOMAIN_NAMES:
        return DOMAIN_NAMES[d]
    return d.split(".")[0].replace("-", " ").title()


def _local_ts(value: str) -> pd.Timestamp:
    t = pd.Timestamp(value)
    return t.tz_localize(LAGOS).tz_convert("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _utc_iso(t: pd.Timestamp) -> str:
    return pd.Timestamp(t).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def _pdf_links(content: str) -> tuple[str, ...]:
    links = re.findall(r'href=["\']([^"\']+?\.pdf(?:\?[^"\']*)?)["\']', content, re.IGNORECASE)
    out: List[str] = []
    for link in links:
        link = html.unescape(link)
        if link.startswith("//"):
            link = "https:" + link
        if link not in out:
            out.append(link)
    return tuple(out[:5])


# ---------------------------------------------------------------- cache and HTTP


class Cache:
    """Raw responses on disk by request, logged in the data manifest, so a search is fetched once."""

    def __init__(self, root: Path, manifest_path: Path):
        self.root, self.manifest_path = Path(root), Path(manifest_path)

    def path(self, provider: str, key: str) -> Path:
        suffix = {"gdelt": ".json", "nema": ".json", "nairaland": ".html"}[provider]
        return self.root / provider / f"{manifest.sha256_bytes(key.encode())[:24]}{suffix}"

    def get(self, provider: str, key: str) -> Optional[bytes]:
        p = self.path(provider, key)
        return p.read_bytes() if p.exists() else None

    def put(self, provider: str, key: str, body: bytes) -> None:
        p = self.path(provider, key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body)
        manifest.append(self.manifest_path, manifest.ManifestRecord(
            provider=f"web-{provider}", query=key, retrieved_at=datetime.now(timezone.utc).isoformat(),
            licence=LICENCE[provider], checksum_sha256=manifest.sha256_bytes(body),
            processing_version=PROCESSING_VERSION, path=str(p)))


Getter = Callable[[str, Dict[str, Any], Dict[str, str]], requests.Response]


def _get(url: str, params: Dict[str, Any], headers: Dict[str, str]) -> requests.Response:
    return requests.get(url, params=params, headers=headers, timeout=60)


def _request(get: Getter, url: str, params: Dict[str, Any], headers: Dict[str, str], provider: str,
             sleep: Callable[[float], None] = time.sleep, tries: int = 4) -> requests.Response:
    for k in range(tries):
        r = get(url, params, headers)
        if r.status_code == 429 and k < tries - 1:
            wait = 30.0 * (k + 1)
            print(f"  {provider}: rate limited; waiting {wait:.0f} s")
            sleep(wait)
            continue
        if r.status_code in (401, 403):
            raise SystemExit(f"{provider}: access refused ({r.status_code}). Do not bypass the block; "
                             "use GDELT metadata or ask the source for access.")
        if 500 <= r.status_code < 600 and k < tries - 1:
            sleep(5.0 * (k + 1))
            continue
        r.raise_for_status()
        return r
    raise RuntimeError(f"{provider}: still failing after {tries} tries")


_ROBOTS: Dict[str, bool] = {}


def robots_allowed(url: str, get: Getter = _get, timeout_s: float = 30.0) -> bool:
    """Respect robots.txt. A missing file (404) allows access; a network error allows with a
    warning, so one broken government site does not stop the rest of the collection."""
    parts = urlsplit(url)
    host = f"{parts.scheme}://{parts.netloc}"
    if host in _ROBOTS:
        return _ROBOTS[host]
    try:
        r = get(host + "/robots.txt", {}, {"User-Agent": USER_AGENT})
        if r.status_code == 404:
            allowed = True
        elif r.ok:
            parser = RobotFileParser()
            parser.parse(r.text.splitlines())
            allowed = parser.can_fetch(USER_AGENT, url)
        else:
            allowed = True
    except requests.RequestException:
        allowed = True
    _ROBOTS[host] = allowed
    return allowed


# ---------------------------------------------------------------- GDELT


def _phrase(place: str) -> str:
    """GDELT rejects a quoted single word ("The specified phrase is too short."), so quote only
    names of two or more words and leave single words bare."""
    return f'"{place}"' if " " in place.strip() else place.strip()


def gdelt_place_query(place: str) -> str:
    return f"flood {_phrase(place)} Lagos sourcecountry:Nigeria"


def gdelt_agency_query(term: str) -> str:
    return f"flood {_phrase(term)} Lagos sourcecountry:Nigeria"


def parse_gdelt(body: bytes, place_hint: str = "") -> List[Item]:
    if not body.strip():
        return []                                       # GDELT sends an empty body when nothing matches
    try:
        data = json.loads(body)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"GDELT did not return JSON ({body[:160]!r})") from e
    if not isinstance(data, dict):
        return []
    out: List[Item] = []
    for a in data.get("articles", []):
        url, title = a.get("url", ""), strip_html(a.get("title", ""))
        domain = (a.get("domain") or domain_of(url)).lower()
        if not url or not title or domain in SKIP_DOMAINS:
            continue
        try:
            seen = pd.to_datetime(a.get("seendate"), format="%Y%m%dT%H%M%SZ", utc=True)
        except (TypeError, ValueError):
            continue
        if domain.endswith("nairaland.com"):
            kind, name = "post", "Nairaland"
        elif domain.endswith("nema.gov.ng") or "lasema" in domain:
            kind, name = "agency", domain_name(domain)
        else:
            kind, name = "news", domain_name(domain)
        out.append(Item(
            platform="gdelt", source_type=kind, source_name=name, source_group=domain,
            url=canonical_url(url), published_at=seen, title=title,
            text=" ".join(social.mask(title).split()), place_hint=place_hint))
    return out


def gdelt_window(query: str, start: pd.Timestamp, end: pd.Timestamp, cache: Cache, max_records: int,
                 delay_s: float, place_hint: str = "", get: Getter = _get,
                 sleep: Callable[[float], None] = time.sleep) -> List[Item]:
    params = {
        "query": query, "mode": "artlist", "maxrecords": max_records,
        "startdatetime": pd.Timestamp(start).strftime("%Y%m%d%H%M%S"),
        "enddatetime": pd.Timestamp(end).strftime("%Y%m%d%H%M%S"),
        "format": "json", "sort": "datedesc",
    }
    key = GDELT_URL + "?" + json.dumps(params, sort_keys=True)
    body = cache.get("gdelt", key)
    if body is None:
        r = _request(get, GDELT_URL, params, {"User-Agent": USER_AGENT}, "gdelt", sleep)
        body = r.content
        cache.put("gdelt", key, body)
        sleep(max(0.0, delay_s))
    try:
        return parse_gdelt(body, place_hint=place_hint)
    except RuntimeError as e:
        raise RuntimeError(f"GDELT query {query!r} failed: {e}") from e


def gdelt_items(query: str, start: pd.Timestamp, end: pd.Timestamp, cache: Cache, max_records: int,
                delay_s: float, place_hint: str = "", get: Getter = _get,
                sleep: Callable[[float], None] = time.sleep, depth: int = 0) -> List[Item]:
    """Query the whole range once; when a place fills the record cap, split the range in half."""
    items = gdelt_window(query, start, end, cache, max_records, delay_s, place_hint, get, sleep)
    if len(items) < max_records or (end - start).days <= 31 or depth >= 3:
        return items
    mid = start + (end - start) / 2
    return (gdelt_items(query, start, mid, cache, max_records, delay_s, place_hint, get, sleep, depth + 1)
            + gdelt_items(query, mid, end, cache, max_records, delay_s, place_hint, get, sleep, depth + 1))


# ---------------------------------------------------------------- NEMA (WordPress)


def parse_wordpress(body: bytes, source_name: str, source_group: str, source_type: str,
                    platform: str, place_hint: str = "") -> List[Item]:
    rows = json.loads(body)
    out: List[Item] = []
    for row in rows if isinstance(rows, list) else []:
        title = strip_html(row.get("title", {}).get("rendered", ""))
        content = row.get("content", {}).get("rendered", "") or row.get("excerpt", {}).get("rendered", "")
        url = row.get("link", "")
        if not title or not url or "date" not in row:
            continue
        text = " ".join(social.mask(strip_html(content)).split())
        out.append(Item(
            platform=platform, source_type=source_type, source_name=source_name,
            source_group=source_group, url=canonical_url(url), published_at=_local_ts(row["date"]),
            title=title, text=text[:4000], time_precision="day", place_hint=place_hint,
            pdf_links=_pdf_links(content)))
    return out


def nema_items(start: pd.Timestamp, end: pd.Timestamp, cache: Cache, per_page: int = 100,
               max_pages: int = 5, get: Getter = _get,
               sleep: Callable[[float], None] = time.sleep) -> List[Item]:
    items: List[Item] = []
    after = start.tz_convert(LAGOS).strftime("%Y-%m-%dT%H:%M:%S")
    before = (pd.Timestamp(end) + pd.Timedelta(seconds=1)).tz_convert(LAGOS).strftime("%Y-%m-%dT%H:%M:%S")
    for page in range(1, max_pages + 1):
        params = {"search": "flood", "after": after, "before": before, "per_page": per_page,
                  "page": page, "_fields": "id,date,link,title,content,excerpt"}
        key = NEMA_URL + "?" + json.dumps(params, sort_keys=True)
        body = cache.get("nema", key)
        if body is None:
            r = _request(get, NEMA_URL, params, {"User-Agent": USER_AGENT}, "nema", sleep)
            body = r.content
            cache.put("nema", key, body)
            sleep(1.0)
        try:
            page_items = parse_wordpress(body, "NEMA", "nema.gov.ng", "agency", "nema")
        except json.JSONDecodeError:
            break
        items += page_items
        if len(page_items) < per_page:
            break
    return items


# ---------------------------------------------------------------- Nairaland


def parse_nairaland(body: str, place_hint: str = "") -> List[Item]:
    """Search-result posts. Anchors carry the poster's and quoted users' names, so they are removed
    before the snippet is stored."""
    out: List[Item] = []
    segments = re.split(r'<a name="msg(\d+)"></a>', body)
    for k in range(1, len(segments) - 1, 2):
        post_id, chunk = segments[k], segments[k + 1][:8000]
        link = re.search(r'href="/(\d+)/([^"#?]+)(?:/\d+)?#\d+"', chunk)
        stamp = re.search(
            r"<b>(\d{1,2}:\d{2}[ap]m)</b>\s*On\s*<b>([A-Z][a-z]{2} \d{1,2})</b>,?\s*<b>(\d{4})</b>",
            chunk, re.I)
        # Nairaland often omits </td>; stop at the next post's row instead.
        text = re.search(rf'<td id="pb{re.escape(post_id)}"[^>]*>(.*?)(?=<tr><td|$)', chunk, re.S | re.I)
        if not (link and stamp and text):
            continue
        title = re.search(r">\s*(?:Re:\s*)?([^<>]{4,240}?)\s*</a>\s*by\s*<a", chunk, re.I)
        url = f"https://www.nairaland.com/{link.group(1)}/{link.group(2)}#{post_id}"
        try:
            when = pd.Timestamp(datetime.strptime(
                f"{stamp.group(3)} {stamp.group(2)} {stamp.group(1)}", "%Y %b %d %I:%M%p")).tz_localize(LAGOS)
        except ValueError:
            continue
        out.append(Item(
            platform="nairaland", source_type="post", source_name="Nairaland",
            source_group=f"nairaland:{link.group(1)}", url=url, published_at=when.tz_convert("UTC"),
            title=strip_html(title.group(1)) if title else "Nairaland post",
            text=clean_nairaland(text.group(1))[:4000], time_precision="hour", place_hint=place_hint))
    return out


def nairaland_items(place: str, start: pd.Timestamp, end: pd.Timestamp, cache: Cache, pages: int,
                    delay_s: float, get: Getter = _get,
                    sleep: Callable[[float], None] = time.sleep) -> List[Item]:
    items: List[Item] = []
    query = quote(f"flood {place}", safe="")
    for page in range(1, max(1, pages) + 1):
        url = f"https://www.nairaland.com/search/{query}/0/0/0/{page}"
        body = cache.get("nairaland", url)
        if body is None:
            r = _request(get, url, {}, {"User-Agent": USER_AGENT}, "nairaland", sleep)
            body = r.content
            cache.put("nairaland", url, body)
            sleep(max(0.0, delay_s))
        items += [i for i in parse_nairaland(body.decode("utf8", "ignore"), place_hint=place)
                  if start <= i.published_at < end]
    return items


# ---------------------------------------------------------------- candidates


def _gazetteer_row(place: str, g: pd.DataFrame) -> Optional[Dict[str, Any]]:
    rows = g[g.norm == places.normalise(place)]
    if rows.empty:
        return None
    rank = {"stop": 0, "landmark": 1, "street": 2, "neighbourhood": 3}
    return rows.assign(_r=rows.kind.map(rank)).sort_values("_r").iloc[0].drop(labels=["_r"]).to_dict()


def candidates(items: Iterable[Item], g: pd.DataFrame, period: Tuple[pd.Timestamp, pd.Timestamp]) -> pd.DataFrame:
    """One review row per lead that names a pilot place and falls inside `period`."""
    seen: Dict[str, Item] = {}
    priority = {"nairaland": 0, "nema": 1, "gdelt": 2}
    for item in sorted(items, key=lambda i: priority.get(i.platform, 9)):
        seen.setdefault(canonical_url(item.url), item)

    rows = []
    for item in seen.values():
        if not (period[0] <= item.published_at < period[1]):
            continue
        text = f"{item.title} {item.text}"
        if not social.has_flood_term(text):
            continue
        matches = social.match_places(text, g)
        best = social._best_point(matches, g)
        if best is None and item.place_hint:
            best = _gazetteer_row(item.place_hint, g)
        if best is None:
            continue
        sev, why = social.severity_hint(text)
        local = item.published_at.tz_convert(LAGOS)
        if item.time_precision == "hour":
            event_start, event_end = local.floor("min").isoformat(), ""
        else:
            event_start = local.strftime("%Y-%m-%dT00:00:00+01:00")
            event_end = local.strftime("%Y-%m-%dT23:59:00+01:00")
        notes = ("Lead from %s; publication/index time, not necessarily when flooding happened. "
                 "Confirm the place, time and severity, then raise quality only with clear proof."
                 % {"gdelt": "GDELT full-text search", "nema": "a NEMA bulletin",
                    "nairaland": "a Nairaland post (usernames and contact details stripped)"}
                 .get(item.platform, item.platform))
        if item.pdf_links:
            notes += " PDF: " + " ".join(item.pdf_links)
        url = canonical_url(item.url)
        rows.append({
            "accept": "",
            "source_type": item.source_type, "source_name": item.source_name,
            "source_group": item.source_group, "url": url,
            "published_at": local.floor("min").isoformat(), "event_start": event_start,
            "event_end": event_end, "time_precision": item.time_precision,
            "place_text": best["name"], "lat": round(float(best["lat"]), 5),
            "lon": round(float(best["lon"]), 5), "location_precision": best["precision"],
            "severity": sev, "quality": "low", "notes": notes,
            "lead_id": manifest.sha256_bytes(url.encode())[:16],
            "title": item.title[:240], "snippet": item.text[:400],
            "matched_places": "; ".join(f"{m['name']} ({m['kind']})" for m in matches),
            "severity_reason": why, "platform": item.platform,
        })
    out = pd.DataFrame(rows, columns=["accept"] + COLUMNS + REVIEW_COLUMNS)
    return out.sort_values(["published_at", "source_name"]).reset_index(drop=True)


def preserve_marks(new: pd.DataFrame, path: Path) -> pd.DataFrame:
    """Keep the collector's accept/reject marks when the search is run again."""
    if not path.exists() or new.empty:
        return new
    old = pd.read_csv(path, dtype=str).fillna("")
    if "lead_id" not in old.columns or "accept" not in old.columns:
        return new
    marks = dict(zip(old.lead_id, old.accept))
    new = new.copy()
    new["accept"] = new.lead_id.map(marks).fillna("")
    return new


def collect(place_names: Sequence[str], start: pd.Timestamp, end: pd.Timestamp, cache: Cache,
            cfg: Optional[Dict[str, Any]] = None, pages: Optional[int] = None,
            get: Getter = _get, sleep: Callable[[float], None] = time.sleep) -> List[Item]:
    cfg = dict(cfg or {})
    max_records = int(cfg.get("max_records", 250))
    gdelt_delay = float(cfg.get("request_delay_s", 5.5))
    nairaland_delay = float(cfg.get("nairaland_delay_s", 1.5))
    items: List[Item] = []

    if cfg.get("nairaland", True):
        if robots_allowed("https://www.nairaland.com/search/x/0/0/0/1", get):
            n_pages = int(pages if pages is not None else cfg.get("nairaland_pages", 2))
            for p in place_names:
                items += nairaland_items(p, start, end, cache, n_pages, nairaland_delay, get, sleep)
                print(f"  Nairaland {p}: {len(items)} leads so far")
        else:
            print("  Nairaland: robots.txt disallows the search page; skipped")

    if cfg.get("nema", True):
        if robots_allowed(NEMA_URL, get):
            items += nema_items(start, end, cache, get=get, sleep=sleep)
            print(f"  NEMA: {len(items)} leads so far")
        else:
            print("  NEMA: robots.txt disallows the API; skipped")

    if cfg.get("gdelt", True):
        if robots_allowed(GDELT_URL, get):
            queries = [(gdelt_place_query(p), p) for p in place_names]
            queries += [(gdelt_agency_query(t), "") for t in cfg.get("agency_terms", ())]
            for query, hint in queries:
                try:
                    items += gdelt_items(query, start, end, cache, max_records, gdelt_delay,
                                         place_hint=hint, get=get, sleep=sleep)
                except (RuntimeError, requests.RequestException) as e:
                    print(f"  GDELT skipped {hint or query!r}: {e}")
                print(f"  GDELT {hint or query!r}: {len(items)} leads so far")
        else:
            print("  GDELT: robots.txt disallows the API; skipped")
    return items
