"""Fixtures are SYNTHETIC: rebuilt from the page structures observed while researching
(text-level descriptions), not saved copies of the live HTML. Once real pages are
captured (probe workflow / a local save), add them to tests/fixtures and extend these."""
import datetime as dt
import json

from feis_master.adapters.feisworx import parse_table
from feis_master.adapters.idtana import parse_detail
from feis_master.adapters.rss import parse_feed
from feis_master.http import Page
from feis_master.merge import merge
from feis_master.schema import Feis, fix_url, norm_state, parse_span, platform_of

IDTANA_HTML = """
<html><head><title>St. Ambrose Fall Feis 2026 – The Irish Dance Teachers Association of North America</title></head>
<body><nav>Find a Feis</nav>
<h2>Feis Profile</h2><a href="/feiseanna">Back to Directory</a>
<h1>St. Ambrose Fall Feis 2026</h1>
<h3>Date</h3><p>October 3, 2026</p>
<h3>Location</h3><p>Burbank Airport Marriott Hotel and Convention Center</p><p>2500 N. Hollywood Way</p><p>Burbank</p><p>California</p>
<h3>REGISTRATION LINK</h3><p><a href="http://feisinfo.com">http://feisinfo.com</a></p>
<h3>Host</h3><p>St. Ambrose Irish Dance Association, Inc.</p>
<h3>Region</h3><p>Western US</p>
<h3>Feis Website</h3><p><a href="http://clearyirishdance.com">http://clearyirishdance.com</a></p>
<h3>Email Organizer</h3><p>Name</p><p>Email</p><p>Message</p>
</body></html>"""

IDTANA_RANGE_CANADA = """
<h2>Feis Profile</h2><a>Back to Directory</a><h1>Wilson Bryson Dennis Championships</h1>
<h3>Date</h3><p>June 1, 2024</p><p>– June 2, 2024</p>
<h3>Location</h3><p>Anapilis Halls</p><p>2185 Stavebank Rd Mississauga ON L5C 1T3 Canada</p><p>Mississauga</p><p>Ontario</p>
<h3>REGISTRATION LINK</h3><p>https://feis.link/feis/Wilson-Bryson-Dennis+Championships?id=65e8ec</p>
<h3>Host</h3><p>Wilson Bryson Dennis School of Irish Dance</p>
<h3>Region</h3><p>Eastern Canada</p>
<h3>Feis Website</h3><p>http:www.wbdfeis.ca</p>
"""

FEISWORX_HTML = """
<table><tr><td><table>
<tr><td><b>CO State Championships 2026</b><br>Brighton, CO - Nov 7, 2026<br>Mile High Irish Dance<br>
<a href="mailto:x@example.com">Jane Registrar</a></td>
<td>Late: Oct 20 $10<br>No Cap / Yes<br>Registration is CLOSED<br>FeisWorx</td>
<td><a href="show_reg.php?feis=2421">Who's Registered?</a> <a href="http://example.org/co">Website</a></td></tr>
<tr><td><b>Feis On The Gulf 2027</b><br>St. Petersburg, FL - Jan 23-24, 2027<br>Gulf Academy<br></td>
<td>Registration is Open</td><td><a href="judge_list.php?feis=2426">Judges</a></td></tr>
</table></td></tr></table>"""

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Prairie Feis</title><link>https://example.ca/prairie</link>
<description>&lt;p&gt;Saskatoon, SK - hosted by River City. Entries via feis fwd.&lt;/p&gt;</description></item>
<item><title>Dated Feis March 7-8, 2027</title><link>https://example.ca/dated</link><description>x</description></item>
</channel></rss>"""


def test_idtana_detail_basic():
    f = parse_detail(IDTANA_HTML, "https://idtana.org/events/x/")
    assert f.name == "St. Ambrose Fall Feis 2026"
    assert (f.start_date, f.end_date) == ("2026-10-03", "2026-10-03")
    assert f.venue.startswith("Burbank Airport Marriott")
    assert f.address == "2500 N. Hollywood Way"
    assert (f.city, f.state, f.country) == ("Burbank", "CA", "US")
    assert f.region == "Western US" and f.host.startswith("St. Ambrose")
    assert f.registration_links == {"feisinfo": "http://feisinfo.com"}
    assert f.website == "http://clearyirishdance.com"


def test_idtana_range_canada_and_url_repair():
    f = parse_detail(IDTANA_RANGE_CANADA, "https://idtana.org/events/y/")
    assert (f.start_date, f.end_date) == ("2024-06-01", "2024-06-02")
    assert (f.city, f.state, f.country) == ("Mississauga", "ON", "CA")
    assert f.registration_links == {"feislink": "https://feis.link/feis/Wilson-Bryson-Dennis+Championships?id=65e8ec"}
    assert f.website == "http://www.wbdfeis.ca"


def test_feisworx_rows():
    rows = parse_table(FEISWORX_HTML, "https://www.feisworx.com/feisinfo.php")
    assert [r.name for r in rows] == ["CO State Championships", "Feis On The Gulf"]   # the year FeisWorx adds is dropped
    a, b = rows
    assert (a.city, a.state, a.start_date) == ("Brighton", "CO", "2026-11-07")
    assert a.source_id == "2421" and a.extra["registration_status"] == "Registration is CLOSED"
    assert a.host == "Mile High Irish Dance"
    assert a.website == "http://example.org/co"
    assert (b.start_date, b.end_date, b.state) == ("2027-01-23", "2027-01-24", "FL")
    # privacy: no e-mail or registrant-list URL leaks into stored fields
    blob = str([r.to_dict() for r in rows])
    assert "example.com" not in blob and "show_reg" not in blob


def test_rss_dates_optional():
    items = parse_feed(RSS, {"region": "Western Canada", "country": "CA"}, "wc")
    assert items[0].start_date is None and items[0].region == "Western Canada"
    assert (items[1].start_date, items[1].end_date) == ("2027-03-07", "2027-03-08")


def test_merge_dedupes_and_unions_links():
    a = Feis(name="Cincinnati Feis 2026", start_date="2026-11-07", state="OH",
             source="idtana", source_url="u1", registration_links={"quickfeis": "https://www.quickfeis.com/"})
    b = Feis(name="The Cincinnati Feis", start_date="2026-11-07", state="OH", venue="Oasis",
             source="feisworx", source_url="u2", registration_links={"feisworx": "https://x/"})
    c = Feis(name="Michael Berry Memorial Feis", start_date="2026-11-07", state="MD", source="idtana")
    out = merge([(10, a), (20, b), (10, c)])
    assert len(out) == 2
    cin = next(f for f in out if "Cincinnati" in f.name)
    assert cin.venue == "Oasis"                      # filled from lower-priority source
    assert set(cin.registration_links) == {"quickfeis", "feisworx"}
    assert {s["source"] for s in cin.sources} == {"idtana", "feisworx"}


def test_merge_does_not_join_different_states_or_dates():
    a = Feis(name="Spring Feis", start_date="2027-03-01", state="OH", source="a")
    b = Feis(name="Spring Feis", start_date="2027-03-01", state="TX", source="b")
    c = Feis(name="Spring Feis", start_date="2027-03-08", state="OH", source="c")
    assert len(merge([(1, a), (2, b), (3, c)])) == 3


def test_helpers():
    assert parse_span("Nov 28 - Dec 1, 2026") == (dt.date(2026, 11, 28), dt.date(2026, 12, 1))
    assert parse_span("Sept 5th, 2026") == (dt.date(2026, 9, 5), dt.date(2026, 9, 5))
    assert parse_span("no date here") == (None, None)
    assert norm_state("Arkansas") == ("AR", "US") and norm_state("Quebec") == ("QC", "CA")
    assert fix_url("http:www.debarrairishdance.com") == "http://www.debarrairishdance.com"
    assert fix_url("mailto:a@b.com") is None
    assert platform_of("https://www.quickfeis.com/x") == "quickfeis"
    assert platform_of("https://www.ifeis.net/") == "ifeis"


# ---------------------------------------------------------------- regressions from the first live run
def test_idtana_venue_that_repeats_city_state_is_dropped():
    html = ("<h2>Feis Profile</h2><a>Back to Directory</a><h1>Diamond State Feis</h1>"
            "<h3>Date</h3><p>November 8, 2026</p>"
            "<h3>Location</h3><p>Rogers, Arkansas</p><p>Rogers</p><p>Arkansas</p>"
            "<h3>REGISTRATION LINK</h3><p>https://www.ifeis.net</p>")
    f = parse_detail(html, "https://idtana.org/events/d/")
    assert f.venue is None and (f.city, f.state) == ("Rogers", "AR")


def test_idtana_rest_pagination_with_lowercase_header():
    from feis_master.adapters.idtana import IdtanaAdapter

    class C:
        calls = []
        def get(self, url):
            C.calls.append(url)
            n = 100 if "&page=1&" in url else 5
            rows = [{"id": i, "link": f"https://idtana.org/events/e{i}/", "title": {"rendered": "x"}} for i in range(n)]
            return Page(url, 200, json.dumps(rows), {"x-wp-totalpages": "2"})   # lowercased, as on the runner
    items = IdtanaAdapter("idtana", 10, {})._enumerate_rest(C())
    assert len(items) == 105 and len(C.calls) == 2


def test_idtana_rest_pagination_without_header_uses_short_page():
    from feis_master.adapters.idtana import IdtanaAdapter

    class C:
        def get(self, url):
            first = "&page=1&" in url
            n = 100 if first else 7
            rows = [{"id": i + (0 if first else 1000), "link": "u", "title": {"rendered": ""}} for i in range(n)]
            return Page(url, 200, json.dumps(rows), {})
    assert len(IdtanaAdapter("idtana", 10, {})._enumerate_rest(C())) == 107


def test_merge_matches_overlapping_date_ranges():
    a = Feis(name="Colorado State Championships & Fall Feis", start_date="2026-11-07",
             end_date="2026-11-08", state="CO", source="idtana")
    b = Feis(name="Colorado Fall Feis 2026", start_date="2026-11-08", end_date="2026-11-08",
             state="CO", source="feisworx", extra={"registration_status": "Registration is Open"})
    out = merge([(10, a), (20, b)])
    assert len(out) == 1 and out[0].extra["registration_status"] == "Registration is Open"


def test_merge_keeps_adjacent_day_events_separate():
    a = Feis(name="North Coast Feis", start_date="2027-02-06", end_date="2027-02-06", state="OH", source="a")
    b = Feis(name="North Coast Feis Grade Exams", start_date="2027-02-07", end_date="2027-02-07", state="OH", source="a")
    assert len(merge([(1, a), (1, b)])) == 2


def test_feisworx_reports_unparsed_ids():
    from feis_master.adapters.feisworx import FeisworxAdapter
    html = FEISWORX_HTML + '<a href="show_reg.php?feis=2499">orphan</a>'

    class C:
        def get(self, url):
            return Page(url, 200, html)
    ad = FeisworxAdapter("feisworx", 20, {})
    ad.fetch(C(), {})
    assert any("2499" in w for w in ad.warnings)


def test_registration_sites_win_over_idtana():
    """FeisWorx / QuickFeis first (config priority 5 / 6, IDTANA 10): their name and status win, and IDTANA only
    fills what they left empty, never whether entries are open."""
    import yaml
    from pathlib import Path
    prio = {k: v["priority"] for k, v in yaml.safe_load(Path("config/sources.yml").read_text())["sources"].items()}
    assert prio["feisworx"] < prio["idtana"] and prio["quickfeis"] < prio["idtana"]
    assert all(prio["quickfeis"] < p for k, p in prio.items() if k not in ("feisworx", "quickfeis"))

    idt = Feis(name="North Coast Feis", start_date="2027-02-06", state="OH", region="Mid America",
               venue="Hotel Cleveland", source="idtana", extra={"registration_status": "Registration is Open"})
    fw = Feis(name="The North Coast Feis", start_date="2027-02-06", state="OH", source="feisworx",
              extra={"registration_status": "Registration is CLOSED"})
    qf = Feis(name="Chicago Feis", start_date="2027-05-29", state="IL", source="quickfeis")      # open date TBD
    idt2 = Feis(name="Chicago Feis", start_date="2027-05-29", state="IL", source="idtana", venue="Hall",
                extra={"registration_status": "Registration is Open", "registration_closes": "2027-05-01"})
    out = merge([(prio["idtana"], idt), (prio["feisworx"], fw), (prio["quickfeis"], qf), (prio["idtana"], idt2)])
    nc = next(f for f in out if "North Coast" in f.name)
    assert (nc.name, nc.source, nc.extra["registration_status"]) == ("The North Coast Feis", "feisworx", "Registration is CLOSED")
    assert (nc.region, nc.venue) == ("Mid America", "Hotel Cleveland")       # gaps still filled from IDTANA
    chi = next(f for f in out if f.name == "Chicago Feis")
    assert chi.source == "quickfeis" and chi.venue == "Hall"
    assert "registration_status" not in chi.extra and "registration_closes" not in chi.extra


def test_merge_keeps_same_name_feiseanna_in_different_countries_apart():
    ca = Feis(name="Feile Nollaig", start_date="2026-12-05", country="CA", region="Eastern Canada", source="eastern_canada")
    us = Feis(name="Feile na Nollaig", start_date="2026-12-05", state="CA", country="US", city="Rancho Mirage", source="feisworx")
    out = merge([(5, us), (30, ca)])
    assert len(out) == 2
    assert next(f for f in out if f.source == "feisworx").region is None


def test_idtana_rereads_a_past_page_reused_for_next_year():
    """IDTANA keeps one page per feis and changes its date for the next edition. A past page is skipped
    only while it is untouched; edited after the feis it showed, it is read again."""
    from feis_master.adapters.idtana import IdtanaAdapter, MODIFIED
    page27 = IDTANA_HTML.replace("St. Ambrose Fall Feis 2026", "Reused Feis").replace("October 3, 2026", "February 13, 2027")
    rest = [
        {"id": 1, "link": "https://idtana.org/events/reused/", "title": {"rendered": "Reused Feis"}, "modified": "2026-10-20T09:00:00"},
        {"id": 2, "link": "https://idtana.org/events/old/", "title": {"rendered": "Old Feis"}, "modified": "2023-10-01T09:00:00"},
        {"id": 3, "link": "https://idtana.org/events/seen/", "title": {"rendered": "Seen Feis"}, "modified": "2025-09-01T09:00:00"},
    ]
    fetched = []

    class C:
        def get(self, url):
            if "wp-json" in url:
                return Page(url, 200, json.dumps(rest), {"X-WP-TotalPages": "1"})
            fetched.append(url)
            return Page(url, 200, page27)
    previous = {
        "1": {"name": "Reused Feis", "start_date": "2026-02-07", "source_id": "1", "extra": {}},             # edited after it
        "2": {"name": "Old Feis", "start_date": "2023-11-04", "source_id": "2", "extra": {}},                # edited before it
        "3": {"name": "Seen Feis", "start_date": "2025-08-30", "source_id": "3", "extra": {MODIFIED: "2025-09-01T09:00:00"}},
    }
    out = {f.source_id: f for f in IdtanaAdapter("idtana", 10, {}).fetch(C(), previous)}
    assert fetched == ["https://idtana.org/events/reused/"]
    assert out["1"].start_date == "2027-02-13" and out["1"].extra[MODIFIED] == "2026-10-20T09:00:00"
    assert out["2"].start_date == "2023-11-04" and out["3"].start_date == "2025-08-30"
    rest[2]["modified"] = "2026-11-30T09:00:00"                      # edited again since we stored it
    fetched.clear()
    IdtanaAdapter("idtana", 10, {}).fetch(C(), previous)
    assert "https://idtana.org/events/seen/" in fetched
    assert "page_modified" not in merge([(10, out["1"])])[0].extra    # bookkeeping stays out of the feed


def test_idtana_sitemap_carries_lastmod():
    """IDTANA's REST list answers 401 since late 2026, so events come from the sitemap, lastmod included."""
    from feis_master.adapters.idtana import IdtanaAdapter
    index = ('<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
             '<sitemap><loc>https://idtana.org/wp-sitemap-posts-events-1.xml</loc></sitemap></sitemapindex>')
    events = ('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
              '<url><loc>https://idtana.org/events/san-diego-winter-feis-2/</loc><lastmod>2026-12-02T14:59:09-05:00</lastmod></url>'
              '<url><loc>https://idtana.org/events/no-date/</loc></url></urlset>')

    class C:
        def sitemaps(self, base):
            return ["https://idtana.org/wp-sitemap.xml"]
        def get(self, url):
            return Page(url, 200, index if url.endswith("wp-sitemap.xml") else events)
    items = IdtanaAdapter("idtana", 10, {})._enumerate_sitemap(C())
    assert items == [
        {"id": "san-diego-winter-feis-2", "link": "https://idtana.org/events/san-diego-winter-feis-2/", "title": None, "modified": "2026-12-02T14:59:09-05:00"},
        {"id": "no-date", "link": "https://idtana.org/events/no-date/", "title": None, "modified": None},
    ]


def test_merge_joins_same_city_same_day_under_different_names():
    idt = Feis(name="Marquette University Grade Exams", start_date="2026-12-12", city="Milwaukee", state="WI",
               region="Mid America", source="idtana")
    fw = Feis(name="AMCO Marquette Grade Exams", start_date="2026-12-12", city="Milwaukee", state="WI", source="feisworx")
    feis = Feis(name="Marquette Winter Feis", start_date="2026-12-12", city="Milwaukee", state="WI", source="idtana")
    out = merge([(10, idt), (5, fw), (10, feis)])
    assert len(out) == 2                                   # the exams joined; the feis that day stays its own
    ex = next(f for f in out if "Exams" in f.name)
    assert (ex.source, ex.region) == ("feisworx", "Mid America")


def test_merge_keeps_a_mini_feis_apart_from_the_oireachtas_around_it():
    o = Feis(name="2026 Southern Region Oireachtas", start_date="2026-12-04", end_date="2026-12-06", city="Dallas", state="TX", source="quickfeis")
    m = Feis(name="IDTANA Southern Region Mini Feis", start_date="2026-12-06", city="Dallas", state="TX", source="quickfeis")
    assert len(merge([(6, o), (6, m)])) == 2


def test_idtana_sitemap_skips_category_listing_pages():
    from types import SimpleNamespace

    from feis_master.adapters.idtana import IdtanaAdapter

    xml = ("<urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>"
           "<url><loc>https://idtana.org/category/public/events/</loc></url>"
           "<url><loc>https://idtana.org/events/real-feis/</loc></url></urlset>")

    class C:
        def sitemaps(self, base):
            return [f"{base}/sitemap.xml"]

        def get(self, url):
            return SimpleNamespace(status=200, text=xml)

    items = IdtanaAdapter("idtana", 10, {})._enumerate_sitemap(C())
    assert [i["id"] for i in items] == ["real-feis"]
