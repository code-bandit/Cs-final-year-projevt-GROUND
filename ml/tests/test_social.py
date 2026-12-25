import json

import h3
import pandas as pd
import pytest

from ground.ingest import places, social

RES = 8
STOP = (6.5190, 3.3730)          # "Yaba Bus Stop"
FAR = (6.5095, 3.3711)
CELLS = [h3.latlng_to_cell(*STOP, RES), h3.latlng_to_cell(*FAR, RES)]
PERIOD = (pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2025-08-01", tz="UTC"))


def gaz():
    streets = [{"type": "way", "id": 1, "tags": {"name": "Herbert Macaulay Way", "highway": "primary"},
                "geometry": [{"lat": FAR[0], "lon": FAR[1]}, {"lat": STOP[0], "lon": STOP[1]}]}]
    pois = [{"type": "node", "id": 10, "lat": STOP[0], "lon": STOP[1], "tags": {"name": "Yaba Bus Stop", "highway": "bus_stop"}},
            {"type": "node", "id": 11, "lat": FAR[0], "lon": FAR[1], "tags": {"name": "Yaba", "place": "suburb"}}]
    return places.gazetteer(streets, pois, CELLS, RES)


def post(text, t="2024-07-03 08:00", pid="1", platform="x", group=None):
    return social.Post(platform, pid, f"https://x.com/i/status/{pid}", pd.Timestamp(t, tz="UTC"), social.mask(text),
                       group or f"{platform}:{pid}")


class Resp:
    def __init__(self, body, status=200, headers=None):
        self.content = json.dumps(body).encode()
        self.status_code, self.headers, self.text = status, headers or {}, json.dumps(body)

    def json(self):
        return json.loads(self.content)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def test_mask_removes_handles_phones_emails_and_links():
    t = social.mask("@ade_99 says call 0803 123 4567 or +2348031234567, mail a.b@x.com https://t.co/abc")
    assert "ade_99" not in t and "0803" not in t and "2348031234567" not in t and "a.b@x.com" not in t
    assert t.count("[phone]") == 2 and "@user" in t and "[email]" in t and "[link]" in t


def test_flood_terms_and_severity_hints():
    assert social.has_flood_term("Yaba don flood again") and social.has_flood_term("water don enter our house")
    assert not social.has_flood_term("Floodlight at the stadium")
    assert not social.has_flood_term("traffic at Yaba is bad")
    assert social.severity_hint("flood: water entered homes on Iwaya Road")[0] == 3
    assert social.severity_hint("road impassable, cars stuck")[0] == 2
    assert social.severity_hint("small flood by the gutter") == (1, "")


def test_x_queries_stay_under_the_length_limit_and_cover_every_place():
    names = [f"Place{i:02d}" for i in range(60)] + ["Ebute Metta"]
    qs = social.x_queries(names, max_len=300)
    assert len(qs) > 1 and all(len(q) <= 300 for q in qs)
    assert all(q.endswith("-is:retweet") for q in qs)
    joined = " ".join(qs)
    assert all(n in joined for n in names[:-1]) and '"Ebute Metta"' in joined


def test_x_web_search_link_has_the_dates():
    url = social.x_web_search(["Yaba", "Ebute Metta"], "2024-07-02", "2024-07-04")
    assert url.startswith("https://x.com/search?") and "since%3A2024-07-02" in url and "until%3A2024-07-04" in url


def test_search_x_pages_caches_and_never_asks_for_authors(tmp_path):
    calls = []
    pages = [
        {"data": [{"id": "11", "text": "Flood at Yaba bus stop @someone", "created_at": "2024-07-03T07:00:00.000Z",
                   "conversation_id": "11"}], "meta": {"next_token": "p2"}},
        {"data": [{"id": "12", "text": "RT flood", "created_at": "2024-07-03T08:00:00.000Z", "conversation_id": "12",
                   "referenced_tweets": [{"type": "quoted", "id": "11"}]}], "meta": {}},
    ]

    def get(url, params, headers):
        calls.append(params)
        return Resp(pages[len(calls) - 1])

    cache = social.Cache(tmp_path / "social", tmp_path / "manifest.jsonl")
    a, b = pd.Timestamp("2024-07-02 12:00", tz="UTC"), pd.Timestamp("2024-07-04 00:00", tz="UTC")
    got = social.search_x("tok", "flood Yaba", a, b, cache, get=get, sleep=lambda s: None)
    assert [p.post_id for p in got] == ["11", "12"] and got[1].group == "x:11"          # a quote counts with its source
    assert "@someone" not in got[0].text
    assert calls[0]["start_time"] == "2024-07-02T12:00:00Z" and calls[1]["next_token"] == "p2"
    assert "author_id" not in json.dumps(calls) and "expansions" not in calls[0]
    again = social.search_x("tok", "flood Yaba", a, b, cache, get=lambda *x: pytest.fail("not cached"), sleep=lambda s: None)
    assert len(again) == 2 and len((tmp_path / "manifest.jsonl").read_text().splitlines()) == 2


def test_refused_access_explains_what_is_needed(tmp_path):
    cache = social.Cache(tmp_path, tmp_path / "m.jsonl")
    t = pd.Timestamp("2024-07-03", tz="UTC")
    with pytest.raises(SystemExit, match="paid X API tier"):
        social.search_x("tok", "q", t, t, cache, get=lambda *a: Resp({"title": "Forbidden"}, 403), sleep=lambda s: None)
    with pytest.raises(SystemExit, match="threads_keyword_search"):
        social.search_threads("tok", "q", t, t + pd.Timedelta(days=1), cache, get=lambda *a: Resp({}, 403),
                              sleep=lambda s: None)


def test_rate_limit_waits_then_retries(tmp_path):
    seq = [Resp({}, 429, {"x-rate-limit-reset": "0"}), Resp({"data": [], "meta": {}})]
    waits = []
    t = pd.Timestamp("2024-07-03", tz="UTC")
    social.search_x("tok", "q", t, t, social.Cache(tmp_path, tmp_path / "m.jsonl"), get=lambda *a: seq.pop(0),
                    sleep=waits.append)
    assert waits and waits[0] >= 1


def test_threads_search_never_requests_usernames(tmp_path):
    seen = []

    def get(url, params, headers):
        seen.append(params)
        return Resp({"data": [{"id": "9", "text": "Bariga flood", "timestamp": "2024-07-03T07:00:00+0000",
                               "permalink": "https://www.threads.net/@x/post/abc"}]})

    t = pd.Timestamp("2024-07-03", tz="UTC")
    got = social.search_threads("tok", "Bariga flood", t, t + pd.Timedelta(days=1),
                                social.Cache(tmp_path, tmp_path / "m.jsonl"), get=get, sleep=lambda s: None)
    assert got[0].post_id == "9" and "username" not in seen[0]["fields"]
    assert seen[0]["since"] == int(t.timestamp())


def test_manual_import_checks_rows(tmp_path):
    f = tmp_path / "posts.csv"
    pd.DataFrame({"url": ["https://x.com/a/status/123", "https://x.com/b/status/5", "u"],
                  "created_at": ["2024-07-03T08:15+01:00", "2024-07-03 08:15", "2024-07-03T08:15+01:00"],
                  "text": ["Yaba flood, 08031234567", "x", ""]}).to_csv(f, index=False)
    posts, problems = social.read_manual(f)
    assert [p.post_id for p in posts] == ["123"] and "[phone]" in posts[0].text
    assert posts[0].created_at == pd.Timestamp("2024-07-03 07:15", tz="UTC")
    assert any("row 3" in p and "timezone" in p for p in problems) and any("row 4" in p and "empty" in p for p in problems)


def test_the_most_precise_named_place_wins():
    g = gaz()
    m = social.match_places("Flood at Yaba bus stop on Herbert Macaulay Way", g)
    assert {x["name"] for x in m} == {"Yaba Bus Stop", "Herbert Macaulay Way"}           # "Yaba" alone is inside the stop name
    c = social.candidates([post("Flood at Yaba bus stop on Herbert Macaulay Way, cars stuck")], g, PERIOD).iloc[0]
    assert c.place_text == "Yaba Bus Stop" and c.location_precision == "exact" and c.severity == 2
    assert c.quality == "low" and c.source_type == "post" and c.accept == ""


def test_a_long_street_alone_is_district_and_a_neighbourhood_places_it():
    g = gaz()
    alone = social.candidates([post("Herbert Macaulay Way flooded")], g, PERIOD).iloc[0]
    assert alone.location_precision == "district"
    near = social.candidates([post("Herbert Macaulay Way flooded in Yaba")], g, PERIOD).iloc[0]
    assert near.location_precision == "street" and (near.lat, near.lon) == FAR


def test_candidates_skip_posts_without_flooding_a_place_or_outside_the_period():
    g = gaz()
    ps = [post("Traffic at Yaba bus stop", pid="1"), post("Flood everywhere in Lekki", pid="2"),
          post("Flood at Yaba bus stop", t="2026-06-28 08:00", pid="3"),           # hold-out: never
          post("Flood at Yaba bus stop", pid="4"), post("Flood at Yaba bus stop", pid="4")]
    c = social.candidates(ps, g, PERIOD)
    assert list(c.post_id) == ["4"]
    assert c.event_start.iloc[0] == "2024-07-03T09:00:00+01:00"


def test_only_accepted_rows_reach_the_evidence_sheet_without_post_text():
    g = gaz()
    c = social.candidates([post("Flood at Yaba bus stop", pid="1"), post("Yaba flood", pid="2")], g, PERIOD)
    c["accept"] = ["Yes", ""]
    rows, problems = social.accepted(c)
    assert len(rows) == 1 and not problems and "post_text" not in rows and list(rows.columns) == social.COLUMNS
    c["accept"] = ["maybe", "no"]
    assert social.accepted(c)[1] == ["accept must be yes or no, found 'maybe'"]


def test_accepted_rows_pass_the_evidence_checker():
    from ground.ingest import evidence

    g = gaz()
    c = social.candidates([post("Flood at Yaba bus stop, water entered houses")], g, PERIOD).assign(accept="yes")
    rows, _ = social.accepted(c)
    ok, problems = evidence.check(rows.astype(str), CELLS, RES, PERIOD, "social")
    assert not problems and ok.cell_id.iloc[0] == CELLS[0] and int(ok.severity.iloc[0]) == 3


def test_posts_are_stored_once(tmp_path):
    path = tmp_path / "p.parquet"
    social.save_posts([post("a", pid="1"), post("b", pid="2")], path)
    allp = social.save_posts([post("a2", pid="1")], path)
    assert len(allp) == 2 and sorted(p.post_id for p in social.load_posts(path)) == ["1", "2"]


def test_threads_dates_are_clipped_to_what_the_api_accepts(tmp_path):
    seen = []
    cache = social.Cache(tmp_path, tmp_path / "m.jsonl")
    get = lambda url, params, headers: seen.append(params) or Resp({"data": []})
    social.search_threads("tok", "q", pd.Timestamp("2023-01-01", tz="UTC"), pd.Timestamp("2024-01-01", tz="UTC"),
                          cache, get=get, sleep=lambda s: None)
    assert seen[0]["since"] == social.THREADS_MIN_SINCE and social.THREADS_URL.startswith("https://graph.threads.com/")
    assert social.search_threads("tok", "q", pd.Timestamp("2023-01-01", tz="UTC"), pd.Timestamp("2023-02-01", tz="UTC"),
                                 cache, get=get, sleep=lambda s: None) == [] and len(seen) == 1


def test_manual_x_links_lose_the_account_name(tmp_path):
    f = tmp_path / "p.csv"
    pd.DataFrame({"url": ["https://x.com/some_person/status/123?s=20"], "created_at": ["2024-07-03T08:00+01:00"],
                  "text": ["Yaba flood"]}).to_csv(f, index=False)
    posts, _ = social.read_manual(f)
    assert posts[0].url == "https://x.com/i/status/123" and "some_person" not in posts[0].url


def test_threads_check_tells_public_results_from_own_posts():
    def api(results):
        def get(url, params, headers):
            if url.endswith("/me"):
                return Resp({"id": "1", "username": "Me.Account"})
            return Resp({"data": [{"id": str(i), "permalink": f"https://www.threads.com/@{u}/post/x{i}"}
                                  for i, u in enumerate(results)]})
        return get
    own_only = social.threads_check("t", api(["me.account", "me.account"]))
    assert own_only == {"valid": True, "search": True, "results": 2, "public_results": 0}
    assert social.threads_check("t", api(["me.account", "someone"]))["public_results"] == 1
    assert social.threads_check("t", lambda *a: Resp({"error": "bad token"}, 400))["valid"] is False


def test_token_refresh_and_exchange_and_dotenv(tmp_path):
    got = []
    def get(url, params, headers):
        got.append((url, params))
        return Resp({"access_token": "NEW", "expires_in": 5184000})
    assert social.threads_refresh("OLD", get) == ("NEW", 5184000)
    assert got[0][0].endswith("/refresh_access_token") and got[0][1]["grant_type"] == "th_refresh_token"
    assert social.threads_exchange("SHORT", "SECRET", get)[0] == "NEW" and got[1][1]["grant_type"] == "th_exchange_token"
    env = tmp_path / ".env"
    env.write_text("A=1\nTHREADS_ACCESS_TOKEN=OLD\n")
    social.set_dotenv(env, "THREADS_ACCESS_TOKEN", "NEW")
    social.set_dotenv(env, "B", "2")
    assert env.read_text() == "A=1\nTHREADS_ACCESS_TOKEN=NEW\nB=2\n" and (env.stat().st_mode & 0o777) == 0o600


def test_threads_login_link_and_code_swap():
    url = social.threads_login_url("123", "https://example.org/cb")
    assert url.startswith("https://threads.net/oauth/authorize?") and "client_id=123" in url
    assert "threads_keyword_search" in url and "response_type=code" in url
    assert social.threads_code_from("https://example.org/cb?code=AbC123&state=ground#_") == "AbC123"
    assert social.threads_code_from(" AbC123#_ ") == "AbC123"
    sent = {}

    def post(url, data, timeout):
        sent.update(url=url, **data)
        return Resp({"access_token": "SHORT", "user_id": 1})
    assert social.threads_code_token("123", "SECRET", "https://example.org/cb", "AbC123", post) == "SHORT"
    assert sent["url"].endswith("/oauth/access_token") and sent["grant_type"] == "authorization_code"


def test_qa_d15_water_in_houses_and_deaths_are_severity_3():
    for t in ["Yaba flood: water in houses on Iwaya Road", "flood, water inside houses at Makoko",
              "two people drowned in the Akoka flood", "a child was swept away by flood in Bariga"]:
        assert social.severity_hint(t)[0] == 3, t


def test_qa_d14_same_text_from_two_posts_is_flagged_as_a_copy():
    g = gaz()
    ps = [post("Flood at Yaba bus stop, water to the knee https://t.co/a", pid="10"),
          post("Flood at Yaba bus stop, water to the knee https://t.co/b", t="2024-07-03 09:00", pid="11"),
          post("Flood at Yaba bus stop again", t="2024-07-03 10:00", pid="12")]
    c = social.candidates(ps, g, PERIOD).set_index("post_id")
    assert "Same text" not in c.loc["10", "notes"]
    assert "Same text as post 10" in c.loc["11", "notes"]
    assert "Same text" not in c.loc["12", "notes"]
