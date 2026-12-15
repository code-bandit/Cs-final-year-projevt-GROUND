import json

import h3
import pandas as pd
import pytest

from ground.ingest import places, social, web

RES = 8
STOP = (6.5190, 3.3730)          # "Yaba Bus Stop"
FAR = (6.5095, 3.3711)
CELLS = [h3.latlng_to_cell(*STOP, RES), h3.latlng_to_cell(*FAR, RES)]
PERIOD = (pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2025-08-01", tz="UTC"))


def gaz():
    streets = [{"type": "way", "id": 1, "tags": {"name": "Herbert Macaulay Way", "highway": "primary"},
                "geometry": [{"lat": FAR[0], "lon": FAR[1]}, {"lat": STOP[0], "lon": STOP[1]}]}]
    pois = [{"type": "node", "id": 10, "lat": STOP[0], "lon": STOP[1],
             "tags": {"name": "Yaba Bus Stop", "highway": "bus_stop"}},
            {"type": "node", "id": 11, "lat": FAR[0], "lon": FAR[1], "tags": {"name": "Yaba", "place": "suburb"}}]
    return places.gazetteer(streets, pois, CELLS, RES)


class Resp:
    def __init__(self, body, status=200, headers=None):
        self.content = body if isinstance(body, bytes) else body.encode()
        self.status_code, self.headers = status, headers or {}
        self.text = self.content.decode()

    @property
    def ok(self):
        return self.status_code < 400

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


@pytest.fixture(autouse=True)
def _forget_robots():
    web._ROBOTS.clear()
    yield
    web._ROBOTS.clear()


def art(url, title="Flood at Yaba bus stop", seendate="20240703T081500Z", domain=None):
    return {"url": url, "title": title, "seendate": seendate, "domain": domain or web.domain_of(url)}


def item(url, title, text, platform="gdelt", stype="news", when="2024-07-03 08:00", hint="", precision="day"):
    name = {"gdelt": "Punch", "nema": "NEMA", "nairaland": "Nairaland"}[platform]
    group = {"gdelt": "punchng.com", "nema": "nema.gov.ng", "nairaland": "nairaland:1234567"}[platform]
    return web.Item(platform=platform, source_type=stype, source_name=name, source_group=group, url=url,
                    published_at=pd.Timestamp(when, tz="UTC"), title=title, text=social.mask(text),
                    time_precision=precision, place_hint=hint)


def nairaland_page():
    return """
    <table><tr><td class="bold l pu">
    <a name="msg9001"></a>
    <a href="/1234567/flood-in-lagos-again#9001">Flood in Lagos again</a> by <a href="/x">ade_99</a>
    <b>08:15am</b> On <b>Jul 03</b>, <b>2024</b>
    <td id="pb9001" class="pd">Yaba bus stop is under water, call 0803 123 4567 <a href="/x">quote</a>
    <tr><td class="bold l pu">
    <a name="msg9002"></a>
    <a href="/1234567/flood-in-lagos-again/1#9002">Re: Flood in Lagos again</a> by <a href="/y">b</a>
    <b>09:00am</b> On <b>Jul 04</b>, <b>2024</b>
    <td id="pb9002" class="pd">Lekki flooded
    """


def test_links_and_snippets_are_canonical_and_plain():
    assert web.canonical_url("HTTPS://www.Punchng.com/x/?utm_source=t#top") == "https://punchng.com/x"
    assert "script" not in web.strip_html("<script>x()</script><p>Flood &amp; rain</p>")
    assert web.domain_name("punchng.com") == "Punch" and web.domain_name("nema.gov.ng") == "NEMA"


def test_gdelt_queries_quote_only_multiword_names():
    assert web.gdelt_place_query("Yaba") == "flood Yaba Lagos sourcecountry:Nigeria"
    assert '"Ebute Metta"' in web.gdelt_place_query("Ebute Metta")
    assert '"Lagos State Emergency Management Agency"' in web.gdelt_agency_query(
        "Lagos State Emergency Management Agency")


def test_a_gdelt_empty_body_means_no_results():
    assert web.parse_gdelt(b"") == [] and web.parse_gdelt(b"  \n") == []
    assert web.parse_gdelt(b"{}") == [] and web.parse_gdelt(b"[]") == []


def test_gdelt_keeps_news_agency_and_forum_links_but_skips_social_media():
    body = json.dumps({"articles": [
        art("https://www.punchng.com/flood-yaba/?utm_source=x#top", title="Flood hits <b>Yaba</b>"),
        art("https://www.nairaland.com/1234567/flood"),
        art("https://nema.gov.ng/flood-update/"),
        art("https://www.facebook.com/post/1"),
        art("https://punchng.com/broken", seendate="not a date"),
        {"url": "", "title": "no link", "seendate": "20240703T081500Z"},
    ]}).encode()
    got = web.parse_gdelt(body, place_hint="Yaba")
    assert [i.url for i in got] == ["https://punchng.com/flood-yaba", "https://nairaland.com/1234567/flood",
                                    "https://nema.gov.ng/flood-update"]
    assert [(i.source_type, i.source_name) for i in got] == [
        ("news", "Punch"), ("post", "Nairaland"), ("agency", "NEMA")]
    assert got[0].title == "Flood hits Yaba" and got[0].place_hint == "Yaba"
    assert got[0].published_at == pd.Timestamp("2024-07-03 08:15", tz="UTC")


def test_a_full_gdelt_page_is_split_so_older_articles_are_not_lost(tmp_path):
    calls = []

    def get(url, params, headers):
        calls.append(params)
        n = len(calls)
        return Resp(json.dumps({"articles": [art(f"https://punchng.com/a{n}-{k}") for k in range(2)]}))

    cache = web.Cache(tmp_path / "web", tmp_path / "m.jsonl")
    t0 = pd.Timestamp("2024-07-01", tz="UTC")
    got = web.gdelt_items("flood Yaba", t0, t0 + pd.Timedelta(days=40), cache, 2, 0.0,
                          get=get, sleep=lambda s: None)
    assert len(calls) == 3 and len(got) == 4        # the full page is replaced by its two halves
    assert calls[0]["startdatetime"] == "20240701000000" and calls[0]["enddatetime"] == "20240810000000"
    assert calls[0]["mode"] == "artlist" and calls[0]["sort"] == "datedesc"


def test_a_network_error_in_one_query_does_not_stop_the_collection(tmp_path):
    calls = []

    def get(url, params, headers):
        if "robots.txt" in url:
            return Resp(b"", 404)
        calls.append(url)
        raise web.requests.ConnectionError("boom")

    cache = web.Cache(tmp_path / "web", tmp_path / "m.jsonl")
    got = web.collect(["Yaba", "Akoka"], pd.Timestamp("2024-07-01", tz="UTC"),
                      pd.Timestamp("2024-07-09", tz="UTC"), cache,
                      {"gdelt": True, "nema": False, "nairaland": False, "request_delay_s": 0.0},
                      get=get, sleep=lambda s: None)
    assert got == [] and len(calls) == 2        # the second query still ran after the first failed


def test_rate_limit_exhaustion_skips_only_that_query(tmp_path):
    calls = []

    def get(url, params, headers):
        if "robots.txt" in url:
            return Resp(b"", 404)
        calls.append(params)
        return Resp(b"slow down", 429)

    cache = web.Cache(tmp_path / "web", tmp_path / "m.jsonl")
    got = web.collect(["Yaba", "Akoka"], pd.Timestamp("2024-07-01", tz="UTC"),
                      pd.Timestamp("2024-07-09", tz="UTC"), cache,
                      {"gdelt": True, "nema": False, "nairaland": False, "request_delay_s": 0.0},
                      get=get, sleep=lambda s: None)
    assert got == [] and len(calls) == 8        # four tries each; the run still reaches Akoka


def test_gdelt_response_is_fetched_once_and_logged(tmp_path):
    calls = []

    def get(url, params, headers):
        calls.append(params)
        return Resp(json.dumps({"articles": [art("https://punchng.com/flood-yaba")]}))

    cache = web.Cache(tmp_path / "web", tmp_path / "m.jsonl")
    a = pd.Timestamp("2024-07-01", tz="UTC")
    first = web.gdelt_window("flood Yaba", a, a + pd.Timedelta(days=1), cache, 10, 0.0,
                             get=get, sleep=lambda s: None)
    again = web.gdelt_window("flood Yaba", a, a + pd.Timedelta(days=1), cache, 10, 0.0,
                             get=lambda *x: pytest.fail("served from cache"), sleep=lambda s: None)
    assert [i.url for i in first] == [i.url for i in again] == ["https://punchng.com/flood-yaba"]
    assert len(calls) == 1 and len((tmp_path / "m.jsonl").read_text().splitlines()) == 1


def test_robots_refusal_is_respected_and_a_missing_file_allows_access():
    robots = "User-agent: *\nDisallow: /search\n"
    get = lambda *a: Resp(robots)
    assert web.robots_allowed("https://www.nairaland.com/search/flood/0/0/0/1", get=get) is False
    web._ROBOTS.clear()
    assert web.robots_allowed("https://www.nairaland.com/1234567/flood", get=get) is True
    assert web.robots_allowed("https://nema.gov.ng/wp-json/wp/v2/posts", get=lambda *a: Resp(b"", 404)) is True


def test_nema_bulletins_keep_the_date_window_and_pdf_links(tmp_path):
    seen = []
    rows = [{"date": "2024-07-03T10:00:00", "link": "https://nema.gov.ng/flood-update/",
             "title": {"rendered": "Flood update: Lagos"},
             "content": {"rendered": "<p>Water entered homes in Yaba. Call 0803 123 4567.</p>"
                                     "<a href='//nema.gov.ng/sitrep.pdf'>PDF</a>"}}]
    get = lambda url, params, headers: (seen.append(params), Resp(json.dumps(rows)))[1]
    cache = web.Cache(tmp_path / "web", tmp_path / "m.jsonl")
    got = web.nema_items(pd.Timestamp("2024-07-01", tz="UTC"), pd.Timestamp("2024-08-01", tz="UTC"),
                         cache, per_page=10, get=get, sleep=lambda s: None)
    assert len(got) == 1 and got[0].source_type == "agency"
    assert got[0].published_at == pd.Timestamp("2024-07-03 09:00", tz="UTC")
    assert "[phone]" in got[0].text and "0803" not in got[0].text
    assert got[0].pdf_links == ("https://nema.gov.ng/sitrep.pdf",)
    assert seen[0]["search"] == "flood"
    assert seen[0]["after"] == "2024-07-01T01:00:00" and seen[0]["before"] == "2024-08-01T01:00:01"


def test_nairaland_posts_lose_names_phones_and_links():
    got = web.parse_nairaland(nairaland_page(), place_hint="Yaba")
    assert len(got) == 2
    first = got[0]
    assert first.url == "https://www.nairaland.com/1234567/flood-in-lagos-again#9001"
    assert first.title == "Flood in Lagos again" and got[1].title == "Flood in Lagos again"
    assert first.published_at == pd.Timestamp("2024-07-03 07:15", tz="UTC")
    assert first.time_precision == "hour" and first.place_hint == "Yaba"
    assert "ade_99" not in first.text and "0803" not in first.text and "[phone]" in first.text
    assert "quote" not in first.text and "Yaba bus stop" in first.text


def test_nairaland_search_keeps_only_posts_inside_the_period(tmp_path):
    calls = []
    get = lambda url, params, headers: (calls.append(url), Resp(nairaland_page()))[1]
    cache = web.Cache(tmp_path / "web", tmp_path / "m.jsonl")
    a = pd.Timestamp("2024-07-04T00:00+01:00")
    b = pd.Timestamp("2024-07-05T00:00+01:00")
    got = web.nairaland_items("Yaba", a, b, cache, 1, 0.0, get=get, sleep=lambda s: None)
    assert [i.url for i in got] == ["https://www.nairaland.com/1234567/flood-in-lagos-again/1#9002"]
    assert "search/flood%20Yaba" in calls[0]


def test_candidates_require_flooding_at_a_place_and_keep_one_row_per_link():
    g = gaz()
    dupe = "https://punchng.com/flood-yaba"
    items = [
        item(dupe, "Flood at Yaba bus stop", "water entered homes"),
        item(dupe + "/?utm=x", "Flood at Yaba bus stop", "water entered homes"),
        item("https://www.nairaland.com/1234567/x#9001", "Flood at Yaba bus stop",
             "cars stuck on Herbert Macaulay Way", platform="nairaland", stype="post",
             when="2024-07-03 09:00", precision="hour"),
        item("https://punchng.com/traffic", "Traffic at Yaba", "gridlock for hours"),
        item("https://punchng.com/lekki", "Flood in Lekki", "water everywhere"),
        item("https://punchng.com/old", "Flood at Yaba bus stop", "x", when="2026-07-01 08:00"),
    ]
    c = web.candidates(items, g, PERIOD)
    assert len(c) == 2 and c.accept.tolist() == ["", ""]
    news, post = c.iloc[0], c.iloc[1]
    assert news.platform == "gdelt" and news.source_type == "news" and news.source_name == "Punch"
    assert news.place_text == "Yaba Bus Stop" and news.location_precision == "exact"
    assert news.event_start == "2024-07-03T00:00:00+01:00" and news.event_end == "2024-07-03T23:59:00+01:00"
    assert post.platform == "nairaland" and post.time_precision == "hour"
    assert post.event_start == "2024-07-03T10:00:00+01:00" and post.event_end == ""
    assert all(len(x) == 16 for x in c.lead_id) and c.quality.tolist() == ["low", "low"]
    assert "not necessarily when flooding happened" in news.notes


def test_a_place_from_the_query_places_a_lead_that_names_no_place():
    g = gaz()
    c = web.candidates([item("https://punchng.com/a", "Flood alert", "avoid the area today", hint="Yaba")],
                       g, PERIOD)
    assert len(c) == 1 and c.place_text.iloc[0] == "Yaba" and c.location_precision.iloc[0] == "neighbourhood"


def test_accepted_web_leads_pass_the_evidence_checker():
    from ground.ingest import evidence

    g = gaz()
    c = web.candidates([item("https://punchng.com/flood-yaba", "Flood at Yaba bus stop",
                             "water entered homes")], g, PERIOD).assign(accept="yes")
    rows, problems = social.accepted(c)
    assert not problems and "snippet" not in rows and list(rows.columns) == social.COLUMNS
    ok, problems = evidence.check(rows.astype(str), CELLS, RES, PERIOD, "web")
    assert not problems and ok.cell_id.iloc[0] == h3.latlng_to_cell(*STOP, RES)
    assert int(ok.severity.iloc[0]) == 3


def test_rerunning_the_search_keeps_the_collectors_answers(tmp_path):
    g = gaz()
    path = tmp_path / "web_leads.csv"
    first = web.candidates([item("https://punchng.com/a", "Flood at Yaba bus stop", "water entered homes")],
                           g, PERIOD)
    first["accept"] = "yes"
    first.to_csv(path, index=False)
    again = web.preserve_marks(web.candidates([
        item("https://punchng.com/a", "Flood at Yaba bus stop", "water entered homes"),
        item("https://punchng.com/b", "Yaba flooded", "cars stuck")], g, PERIOD), path)
    assert again.accept.tolist() == ["yes", ""]
