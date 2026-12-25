"""Flood reports from X and Threads, turned into candidate evidence for a person to check (D-022).

Posts are never labels. Every post becomes a candidate row in the evidence-sheet format with
quality `low` and a suggested place, time and severity; a collector reads it, accepts or rejects it,
and only accepted rows go into ml/data/raw/evidence/ (docs/evidence_collection.md). Under protocol
v1 a single low-quality post never makes a positive on its own.

Where posts come from:
  x        X API v2 full-archive search (/2/tweets/search/all), which needs a paid access tier.
           X_BEARER_TOKEN in the environment or ground/.env. The free tier's recent search only
           reaches back 7 days, which is no use for 2024-2025.
  threads  Threads API keyword search (graph.threads.com/v1.0/keyword_search). Needs threads_basic
           and threads_keyword_search; until Meta's App Review approves the latter, search covers only
           the token owner's own posts. Advanced Access needs Business Verification. Limit: 2,200
           queries per user per rolling 24 h. THREADS_ACCESS_TOKEN (long-lived, 60 days; refresh it
           with `threads-token refresh`).
  manual   a CSV the team fills by hand from the X website (its search takes since:/until: for
           free, see `x_web_search`): url, created_at (with timezone), text. Always available.

Privacy (handbook §13): no usernames, author ids, names or faces are requested or stored. Text is
kept with @handles, phone numbers and e-mail addresses masked, only so the reviewer can judge it.
Searches stay inside the training period until the protocol is frozen (no hold-out evidence, §6).
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import quote

import pandas as pd
import requests

from ground.ingest import manifest, places
from ground.ingest.evidence import COLUMNS

X_URL = "https://api.x.com/2/tweets/search/all"
THREADS_HOST = "https://graph.threads.com"
THREADS_URL = THREADS_HOST + "/v1.0/keyword_search"
THREADS_MIN_SINCE = 1688540400        # the API refuses an earlier `since` (5 Jul 2023)
THREADS_DAILY_QUERIES = 2200          # per user, rolling 24 h, across all apps; empty results don't count
LICENCE = {"x": "X Developer Agreement; research use, no redistribution of post content",
           "threads": "Meta Platform Terms; research use, no redistribution of post content"}
PROCESSING_VERSION = "social-v1"

FLOOD_TERMS = ("flood", "flooded", "flooding", "floods", "submerged", "waterlogged", "overflow", "overflowed",
               "water don enter", "water full", "ikun omi", "ìkún omi", "agbara")
# Severity hints, checked strongest first. Only a hint: the collector sets the severity.
SEVERITY_HINTS = (
    (3, ("enter house", "entered house", "inside house", "into homes", "into houses", "entered homes",
         "water don enter", "inside our compound", "into shops", "entered shops", "sacked residents",
         "residents trapped", "evacuat",
         # QA D-15: common wordings for water in buildings, and loss of life
         "water in houses", "in houses", "inside houses", "in homes", "inside homes", "into our house", "in our house",
         "drowned", "swept away", "died", "dead", "killed", "lost their lives", "lost his life", "lost her life")),
    (2, ("impassable", "can't pass", "cannot pass", "couldn't pass", "no way to pass", "cars submerged",
         "vehicles submerged", "car submerged", "stranded", "stuck", "knee", "waist", "chest", "cut off",
         "road blocked", "abandoned their cars", "abandoned cars")),
)


@dataclass(frozen=True)
class Post:
    platform: str               # x | threads | manual
    post_id: str
    url: str
    created_at: pd.Timestamp    # UTC
    text: str                   # masked
    group: str                  # replies in one conversation, quotes and reposts share a group

    def as_row(self) -> Dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------- text


def mask(text: str) -> str:
    """Remove what could identify a person: @handles, phone numbers, e-mail addresses, links."""
    t = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[email]", text)
    t = re.sub(r"(?<!\w)@\w{1,30}", "@user", t)
    t = re.sub(r"https?://\S+", "[link]", t)
    t = re.sub(r"(?<!\d)(?:\+?234|0)[\s-]?[789][01]\d(?:[\s-]?\d){7}(?!\d)", "[phone]", t)
    return " ".join(t.split())


def has_flood_term(text: str) -> bool:
    t = text.lower()
    return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", t) for w in FLOOD_TERMS)


def severity_hint(text: str) -> Tuple[int, str]:
    t = text.lower()
    for sev, words in SEVERITY_HINTS:
        hit = [w for w in words if w in t]
        if hit:
            return sev, hit[0]
    return 1, ""


# ---------------------------------------------------------------- queries


def x_queries(place_names: Sequence[str], max_len: int = 1024) -> List[str]:
    """X search queries: flood terms AND (place OR place ...), split to stay under max_len."""
    terms = "(" + " OR ".join(f'"{w}"' if " " in w else w for w in FLOOD_TERMS if w.isascii()) + ")"
    tail = " -is:retweet"
    out, cur = [], []
    for p in place_names:
        tok = f'"{p}"' if " " in p else p
        trial = f"{terms} ({' OR '.join(cur + [tok])}){tail}"
        if cur and len(trial) > max_len:
            out.append(f"{terms} ({' OR '.join(cur)}){tail}")
            cur = [tok]
        else:
            cur.append(tok)
    if cur:
        out.append(f"{terms} ({' OR '.join(cur)}){tail}")
    return out


def x_web_search(place_names: Sequence[str], since: str, until: str) -> str:
    """A link to X's own search page for one date range (free, in a browser, signed in).
    since/until are dates (YYYY-MM-DD); until is exclusive on X."""
    names = " OR ".join(f'"{p}"' if " " in p else p for p in place_names)
    q = f"(flood OR flooded OR flooding OR submerged) ({names}) since:{since} until:{until}"
    return "https://x.com/search?f=live&q=" + quote(q)


# ---------------------------------------------------------------- API clients


def _iso(t: pd.Timestamp) -> str:
    return pd.Timestamp(t).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


class Cache:
    """Raw API pages on disk by request, logged in the data manifest, so a search is paid for once."""

    def __init__(self, root: Path, manifest_path: Path):
        self.root, self.manifest_path = Path(root), Path(manifest_path)

    def path(self, platform: str, key: str) -> Path:
        return self.root / platform / f"{manifest.sha256_bytes(key.encode())[:24]}.json"

    def get(self, platform: str, key: str) -> Optional[Dict[str, Any]]:
        p = self.path(platform, key)
        return json.loads(p.read_text(encoding="utf8")) if p.exists() else None

    def put(self, platform: str, key: str, body: bytes) -> None:
        p = self.path(platform, key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body)
        manifest.append(self.manifest_path, manifest.ManifestRecord(
            provider=f"social-{platform}", query=key, retrieved_at=datetime.now(timezone.utc).isoformat(),
            licence=LICENCE[platform], checksum_sha256=manifest.sha256_bytes(body),
            processing_version=PROCESSING_VERSION, path=str(p)))


Getter = Callable[[str, Dict[str, Any], Dict[str, str]], requests.Response]


def _get(url: str, params: Dict[str, Any], headers: Dict[str, str]) -> requests.Response:
    return requests.get(url, params=params, headers=headers, timeout=60)


def _request(get: Getter, url: str, params: Dict[str, Any], headers: Dict[str, str], platform: str,
             sleep: Callable[[float], None] = time.sleep, tries: int = 4) -> requests.Response:
    for k in range(tries):
        r = get(url, params, headers)
        if r.status_code == 429 and k < tries - 1:
            reset = r.headers.get("x-rate-limit-reset")
            wait = max(1.0, float(reset) - time.time()) if reset else 60.0 * (k + 1)
            print(f"  {platform}: rate limited; waiting {wait:.0f} s")
            sleep(min(wait, 900))
            continue
        if r.status_code in (401, 403):
            raise SystemExit(f"{platform}: access refused ({r.status_code}): {r.text[:200]}. "
                             + ("Full-archive search needs a paid X API tier and X_BEARER_TOKEN."
                                if platform == "x" else
                                "Keyword search needs a Meta app approved for threads_keyword_search "
                                "and THREADS_ACCESS_TOKEN."))
        r.raise_for_status()
        return r
    raise RuntimeError(f"{platform}: still rate limited after {tries} tries")


def search_x(token: str, query: str, start: pd.Timestamp, end: pd.Timestamp, cache: Cache,
             max_pages: int = 5, get: Getter = _get, sleep: Callable[[float], None] = time.sleep) -> List[Post]:
    """Full-archive search, newest first, at most max_pages x 100 posts (X bills per post read)."""
    headers = {"Authorization": f"Bearer {token}"}
    params: Dict[str, Any] = {"query": query, "start_time": _iso(start), "end_time": _iso(end), "max_results": 100,
                              "tweet.fields": "created_at,conversation_id,referenced_tweets,lang"}
    posts: List[Post] = []
    for _ in range(max_pages):
        key = X_URL + "?" + json.dumps(params, sort_keys=True)
        body = cache.get("x", key)
        if body is None:
            r = _request(get, X_URL, params, headers, "x", sleep)
            cache.put("x", key, r.content)
            body = r.json()
            sleep(1.1)                           # full-archive search allows one request a second
        for t in body.get("data", []):
            ref = [x["id"] for x in t.get("referenced_tweets", []) if x.get("type") in ("quoted", "retweeted")]
            group = ref[0] if ref else t.get("conversation_id", t["id"])
            posts.append(Post("x", t["id"], f"https://x.com/i/status/{t['id']}",
                              pd.Timestamp(t["created_at"]).tz_convert("UTC"), mask(t.get("text", "")), f"x:{group}"))
        nxt = body.get("meta", {}).get("next_token")
        if not nxt:
            break
        params = {**params, "next_token": nxt}
    return posts


def search_threads(token: str, query: str, start: pd.Timestamp, end: pd.Timestamp, cache: Cache,
                   max_pages: int = 5, get: Getter = _get, sleep: Callable[[float], None] = time.sleep) -> List[Post]:
    """Keyword search between two times. The username field is never requested."""
    since = max(int(pd.Timestamp(start).timestamp()), THREADS_MIN_SINCE)
    until = min(int(pd.Timestamp(end).timestamp()), int(time.time()))
    if until <= since:
        return []
    params: Dict[str, Any] = {"q": query, "search_type": "RECENT", "fields": "id,text,timestamp,permalink",
                              "since": since, "until": until, "limit": 100}
    posts: List[Post] = []
    for _ in range(max_pages):
        key = THREADS_URL + "?" + json.dumps(params, sort_keys=True)
        body = cache.get("threads", key)
        if body is None:
            r = _request(get, THREADS_URL, {**params, "access_token": token}, {}, "threads", sleep)
            cache.put("threads", key, r.content)
            body = r.json()
        for t in body.get("data", []):
            posts.append(Post("threads", t["id"], t.get("permalink", ""), pd.Timestamp(t["timestamp"]).tz_convert("UTC"),
                              mask(t.get("text", "")), f"threads:{t['id']}"))
        after = body.get("paging", {}).get("cursors", {}).get("after")
        if not after or not body.get("data"):
            break
        params = {**params, "after": after}
    return posts


def read_manual(path: Path) -> Tuple[List[Post], List[str]]:
    """Posts copied by hand: columns url, created_at (with timezone), text. Returns (posts, problems)."""
    df = pd.read_csv(path, dtype=str).fillna("")
    missing = {"url", "created_at", "text"} - set(df.columns)
    if missing:
        return [], [f"{path.name}: missing columns {sorted(missing)}"]
    posts, problems = [], []
    for i, r in df.iterrows():
        where = f"{path.name} row {i + 2}"
        try:
            t = pd.Timestamp(r.created_at)
        except ValueError:
            problems.append(f"{where}: created_at {r.created_at!r} is not a date and time")
            continue
        if t.tzinfo is None:
            problems.append(f"{where}: created_at has no timezone; add +01:00 for Lagos time")
            continue
        if not r.text.strip():
            problems.append(f"{where}: text is empty")
            continue
        m = re.search(r"/status(?:es)?/(\d+)", r.url) or re.search(r"/post/([\w-]+)", r.url)
        pid = m.group(1) if m else manifest.sha256_bytes(r.url.encode())[:16]
        url = r.url.strip()
        if re.search(r"(?:x|twitter)\.com/[^/]+/status/\d+", url):
            url = f"https://x.com/i/status/{pid}"      # the same post, without the account name
        posts.append(Post("manual", pid, url, t.tz_convert("UTC"), mask(r.text), f"manual:{pid}"))
    return posts, problems


# ---------------------------------------------------------------- candidates


def match_places(text: str, g: pd.DataFrame, min_len: int = 4) -> List[Dict[str, Any]]:
    """Gazetteer entries named in the text, longest names first, without overlaps
    ("Yaba bus stop" wins over "Yaba")."""
    t = f" {places.normalise(text)} "
    names = sorted({n for n in g.norm.unique() if len(n) >= min_len}, key=len, reverse=True)
    taken: List[Tuple[int, int]] = []
    found = []
    for n in names:
        for m in re.finditer(rf"(?<=\W){re.escape(n)}(?=\W)", t):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            found.append(n)
            break
    rank = {"stop": 0, "landmark": 1, "street": 2, "neighbourhood": 3}
    out = []
    for n in found:
        rows = g[g.norm == n].assign(r=lambda d: d.kind.map(rank)).sort_values("r")
        out.append(rows.iloc[0].to_dict())
    return out


def _best_point(matches: List[Dict[str, Any]], g: pd.DataFrame) -> Optional[Dict[str, Any]]:
    """The most precise place: a stop or landmark; else a street placed near another named place;
    else a neighbourhood."""
    if not matches:
        return None
    exact = [m for m in matches if m["kind"] in ("stop", "landmark")]
    streets = [m for m in matches if m["kind"] == "street"]
    hoods = [m for m in matches if m["kind"] == "neighbourhood"]
    if exact:
        return exact[0]
    if streets:
        anchor = hoods[0] if hoods else None
        rows = g[(g.norm == streets[0]["norm"]) & (g.kind == "street")]
        if anchor is not None:
            d = [places.km(anchor["lat"], anchor["lon"], r.lat, r.lon) for r in rows.itertuples()]
            return rows.iloc[int(pd.Series(d).idxmin())].to_dict()
        best = rows.iloc[0].to_dict()
        if len(rows) > 1:
            best = {**best, "precision": "district"}       # a long street with no hint of which stretch
        return best
    return hoods[0]


REVIEW_COLUMNS = ["accept", "post_text", "matched_places", "severity_reason", "platform", "post_id"]


def candidates(posts: Iterable[Post], g: pd.DataFrame, period: Tuple[pd.Timestamp, pd.Timestamp]) -> pd.DataFrame:
    """One candidate evidence row per post that mentions flooding and a pilot place, inside `period`.
    Columns: `accept` (blank, for the collector), the evidence-sheet columns, then review aids."""
    rows = []
    seen = set()
    first_with_text: dict = {}            # QA D-14: same text posted twice (reposts, copies) is flagged, not counted twice
    for p in posts:
        if (p.platform, p.post_id) in seen or not (period[0] <= p.created_at < period[1]):
            continue
        seen.add((p.platform, p.post_id))
        if not has_flood_term(p.text):
            continue
        matches = match_places(p.text, g)
        best = _best_point(matches, g)
        if best is None:
            continue
        sev, why = severity_hint(p.text)
        key = " ".join(re.sub(r"https?://\S+|[@#]\w+", " ", p.text.lower()).split())
        same = first_with_text.setdefault(key, p.post_id)
        local = p.created_at.tz_convert("Africa/Lagos").floor("min").isoformat()
        rows.append({
            "accept": "",
            "source_type": "post", "source_name": {"x": "X", "threads": "Threads"}.get(p.platform, "X (manual)"),
            "source_group": p.group, "url": p.url, "published_at": local, "event_start": local, "event_end": "",
            "time_precision": "hour", "place_text": best["name"], "lat": round(float(best["lat"]), 5),
            "lon": round(float(best["lon"]), 5), "location_precision": best["precision"], "severity": sev,
            "quality": "low",
            "notes": "From a social post; time is when it was posted; place and severity suggested from the text, check both."
                     + ("" if same == p.post_id else f" Same text as post {same}: probably a copy, count it once."),
            "post_text": p.text[:400], "matched_places": "; ".join(f"{m['name']} ({m['kind']})" for m in matches),
            "severity_reason": why, "platform": p.platform, "post_id": p.post_id,
        })
    out = pd.DataFrame(rows, columns=["accept"] + COLUMNS + REVIEW_COLUMNS[1:])
    return out.sort_values("published_at").reset_index(drop=True)


def accepted(sheet: pd.DataFrame) -> Tuple[pd.DataFrame, List[str]]:
    """Rows the collector marked accept=yes, in the evidence-sheet columns only (no post text).
    Returns (rows, problems); a blank `accept` means not reviewed yet."""
    a = sheet.accept.fillna("").astype(str).str.strip().str.lower()
    bad = sorted(set(a) - {"", "yes", "no", "y", "n"})
    problems = [f"accept must be yes or no, found {v!r}" for v in bad]
    return sheet[a.isin(["yes", "y"])][COLUMNS].reset_index(drop=True), problems


def save_posts(posts: Sequence[Post], path: Path) -> pd.DataFrame:
    """Add posts to the stored set (one row per platform and post id)."""
    new = pd.DataFrame([p.as_row() for p in posts], columns=["platform", "post_id", "url", "created_at", "text", "group"])
    old = pd.read_parquet(path) if path.exists() else new.iloc[0:0]
    allp = pd.concat([old, new], ignore_index=True).drop_duplicates(["platform", "post_id"], keep="last")
    path.parent.mkdir(parents=True, exist_ok=True)
    allp.to_parquet(path, index=False)
    return allp


def load_posts(path: Path) -> List[Post]:
    if not path.exists():
        return []
    df = pd.read_parquet(path)
    return [Post(r.platform, str(r.post_id), r.url, pd.Timestamp(r.created_at).tz_convert("UTC"), r.text, r.group)
            for r in df.itertuples()]


# ---------------------------------------------------------------- Threads token


def threads_check(token: str, get: Getter = _get, query: str = "Lagos") -> Dict[str, Any]:
    """Check a Threads token without storing anything: is it valid, and does keyword search reach
    public posts or only the token owner's own (app not yet approved for threads_keyword_search)?
    Keyword search never returns a post's owner, so results are told apart by their permalink; the
    owner's own name is used for that comparison only and is not kept."""
    me = get(THREADS_HOST + "/v1.0/me", {"fields": "id,username", "access_token": token}, {})
    if me.status_code != 200:
        return {"valid": False, "error": me.text[:300]}
    own = str(me.json().get("username", "")).lower()
    r = get(THREADS_URL, {"q": query, "search_type": "RECENT", "fields": "id,permalink", "limit": 25,
                          "access_token": token}, {})
    if r.status_code != 200:
        return {"valid": True, "search": False, "error": r.text[:300]}
    data = r.json().get("data", [])
    others = sum(1 for d in data if own and f"/@{own}/" not in str(d.get("permalink", "")).lower())
    return {"valid": True, "search": True, "results": len(data), "public_results": others}


def threads_refresh(token: str, get: Getter = _get) -> Tuple[str, int]:
    """Refresh a long-lived token (it must be at least 24 h old and not expired). Returns (token, seconds left)."""
    r = get(THREADS_HOST + "/refresh_access_token", {"grant_type": "th_refresh_token", "access_token": token}, {})
    if r.status_code != 200:
        raise SystemExit(f"threads: refresh refused ({r.status_code}): {r.text[:300]}")
    body = r.json()
    return body["access_token"], int(body.get("expires_in", 0))


def threads_exchange(short_token: str, app_secret: str, get: Getter = _get) -> Tuple[str, int]:
    """Exchange a short-lived token (1 h) for a long-lived one (60 days)."""
    r = get(THREADS_HOST + "/access_token", {"grant_type": "th_exchange_token", "client_secret": app_secret,
                                             "access_token": short_token}, {})
    if r.status_code != 200:
        raise SystemExit(f"threads: exchange refused ({r.status_code}): {r.text[:300]}")
    body = r.json()
    return body["access_token"], int(body.get("expires_in", 0))


THREADS_AUTHORIZE = "https://threads.net/oauth/authorize"
THREADS_SCOPES = ("threads_basic", "threads_keyword_search")


def threads_login_url(app_id: str, redirect_uri: str, scopes: Sequence[str] = THREADS_SCOPES) -> str:
    """The page where the Threads account owner signs in and allows the app (OAuth code flow)."""
    from urllib.parse import urlencode

    return THREADS_AUTHORIZE + "?" + urlencode({"client_id": app_id, "redirect_uri": redirect_uri,
                                                "scope": ",".join(scopes), "response_type": "code",
                                                "state": "ground"})


def threads_code_from(text: str) -> str:
    """The code from the redirected address (or the bare code); Meta appends '#_' to it."""
    from urllib.parse import parse_qs, urlparse

    t = text.strip()
    if "code=" in t:
        t = parse_qs(urlparse(t).query).get("code", [""])[0]
    return t.split("#", 1)[0].strip()


def threads_code_token(app_id: str, app_secret: str, redirect_uri: str, code: str,
                       post: Optional[Callable[..., Any]] = None) -> str:
    """Swap the one-time code for a short-lived (1 h) token."""
    import requests

    post = post or requests.post
    r = post(THREADS_HOST + "/oauth/access_token",
             data={"client_id": app_id, "client_secret": app_secret, "grant_type": "authorization_code",
                   "redirect_uri": redirect_uri, "code": code}, timeout=30)
    if r.status_code != 200:
        raise SystemExit(f"threads: code refused ({r.status_code}): {r.text[:300]}")
    return r.json()["access_token"]


def set_dotenv(path: Path, key: str, value: str) -> None:
    """Write KEY=value into a .env file (replacing an existing line), readable by the owner only."""
    lines = path.read_text(encoding="utf8").splitlines() if path.exists() else []
    out, done = [], False
    for line in lines:
        if line.split("=", 1)[0].strip() == key:
            out.append(f"{key}={value}")
            done = True
        else:
            out.append(line)
    if not done:
        out.append(f"{key}={value}")
    path.write_text("\n".join(out) + "\n", encoding="utf8")
    path.chmod(0o600)
