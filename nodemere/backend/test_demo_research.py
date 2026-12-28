"""Full offline Phase 2 coverage using synthetic HTML and provider envelopes."""
import json
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

from backend.demo_research import ResearchEngine, ResearchStopped, grounded, grounding_rejection, research_demo
from backend.demo_research_facts import Fact, ResearchTarget, SuppliedFact, Evidence, match_listing, listing, price_value, duration_value
from backend.demo_research_providers import MapsProvider, OpenRouterExtractor, RESEARCH_PRESET, RESEARCH_WORKSPACE, ResearchCache
from backend.demo_research_web import (PublicWeb, RobotsPolicy, Page, SourceError, canonical,
                                       domain, public_addresses, pdf_text, _decode_page_bytes)

SITE = "https://salon.example.org"
BOOKING = "https://www.fresha.com/a/salon-example"
TARGET = ResearchTarget(name="Example Salon", city="Portland", state="ME", street="12 Main St",
                        website=SITE, single_location_confirmed=True, phone="2075550100")
MAP_ROW = {"placeId": "p1", "title": "Example Salon", "street": "12 Main Street", "city": "Portland",
           "state": "Maine", "postalCode": "04101", "website": SITE, "phone": "(207) 555-0100",
           "openingHours": [{"day": "Monday", "hours": "9 AM–5 PM"}], "categoryName": "Hair salon"}


def observed_fact(area, entity, field, value, quote, variant="", scope="target"):
    return Fact(area=area, entity=entity, field=field, variant=variant, value=value, quote=quote, scope=scope)


class Maps:
    def __init__(self, rows=(MAP_ROW,)):
        self.rows = rows

    def lookup(self, target, guard):
        guard()
        return [listing(row) for row in self.rows], {"provider": "apify", "status": "SUCCEEDED",
                                                     "observed_at": "2026-12-22T10:00:00Z", "usage_usd": 0.03}


class Extractor:
    def extract(self, target, text, guard):
        guard()
        facts = []
        for line in text.splitlines():
            if line.startswith("Haircut"):
                name, price = line.split(" | ")
                facts.extend([observed_fact("services", name, "name", name, line),
                              observed_fact("services", name, "price", price, line)])
            elif line.startswith("Color | "):
                name, variant, price = line.split(" | ")
                facts.append(observed_fact("services", name, "price", price, line, variant))
            elif "Jane Doe | Stylist" in line:
                facts.extend([observed_fact("staff", "Jane Doe", "name", "Jane Doe", line),
                              observed_fact("staff", "Jane Doe", "role", "Stylist", line)])
            elif line.startswith("Cancel"):
                facts.append(observed_fact("policies", "", "cancellation", line, line))
            elif line.startswith("Shampoo"):
                facts.append(observed_fact("services", "Shampoo", "price", "$30", line))
        return facts, {"provider": "openrouter", "status": "stop", "usage": {"input_tokens": 10}}


def fixture():
    pages = {
        SITE + "/": '<h1>Example Salon</h1><a href="/services">Services</a><a href="/team">Our team</a>'
                    '<a href="/policies">Policies</a><a href="/services?utm_source=foo">Services</a>'
                    '<a href="/checkout">Book now</a><a href="http://127.0.0.1/private">Staff</a>'
                    f'<a href="{BOOKING}">Book now</a><a href="https://booksy.com/wrong">Book now</a>',
        SITE + "/services": "".join(f'<a href="/details/{i}">Item {i}</a>' for i in range(35))
                          + '<p>Color | Senior | $140+</p><p>Color | Junior | $80–$100</p>'
                            '<a href="/price-list.pdf">Price list</a><a href="/services/missing">Service</a>',
        SITE + "/team": '<a href="/jane">Jane Doe</a>',
        SITE + "/jane": "<p>Jane Doe | Stylist</p>",
        SITE + "/policies": "<p>Cancel at least 24 hours in advance.</p>",
        SITE + "/services/duplicate": "<p>Haircut 0 | $50</p>",
        BOOKING: "<p>Example Salon 12 Main Street Portland ME</p><p>Shampoo | $30</p><p>Haircut 0 | $55</p>",
        "https://booksy.com/wrong": "<p>Example Salon 99 Other Road Bangor ME</p><p>Haircut 0 | $500</p>",
    }
    pages.update({SITE + f"/details/{i}": f"<p>Haircut {i} | $50</p>" for i in range(35)})
    pages[SITE + "/sitemap.xml"] = '<urlset><url><loc>' + SITE + '/services/duplicate</loc></url></urlset>'
    calls = []

    def request(url):
        calls.append(url)
        if url.endswith("/robots.txt"):
            return 200, {"content-type": "text/plain"}, "User-agent: *\nDisallow: /private/*\n"
        if url not in pages:
            return 404, {}, ""
        return 200, {"content-type": "text/xml" if url.endswith(".xml") else "text/html"}, pages[url]
    return pages, calls, PublicWeb(request, pause=lambda _: None)


def test_deep_site_booking_conflict_provenance_and_coverage():
    _, calls, web = fixture()
    target = TARGET.model_copy(update={"supplied": [
        SuppliedFact(area="services", entity="Haircut 0", field="price", value="$52"),
        SuppliedFact(area="identity", field="email", value="hello@example.org"),
    ]})
    engine = ResearchEngine(maps=Maps(), extractor=Extractor(), web=web, cache=ResearchCache())
    report = engine.research(target)
    services = [r for r in report["facts"] if r["area"] == "services"]
    assert len({r["entity"] for r in services if r["entity"].startswith("Haircut")}) == 35
    assert sum(url.startswith(SITE + "/details/") for url in calls) == 35
    assert not any("127.0.0.1" in u or "/checkout" in u or "utm_source" in u for u in calls)
    prices = [r for r in services if r["field"] == "price" and r["entity"] == "Haircut 0"]
    assert prices[0]["status"] == "conflict"
    assert prices[0]["selected"] is None
    assert {x["value"] for x in prices[0]["options"]} == {"$50", "$52", "$55"}
    assert [r for r in services if r["entity"] == "Shampoo"][0]["options"][0]["sources"][0]["url"] == BOOKING
    assert {r["variant"]: r["options"][0]["price"]["kind"] for r in services if r["entity"] == "Color"} == {
        "Senior": "starting", "Junior": "range"}
    assert any(r["area"] == "staff" and r["entity"] == "Jane Doe" for r in report["facts"])
    assert any(r["area"] == "policies" and r["field"] == "cancellation" for r in report["facts"])
    assert any(r["kind"] == "conflict" for r in report["questions"])
    assert report["status"] == "partial"
    assert any(r["status"] == "duplicate" for r in report["coverage"]["attempts"])
    assert any(r["status"] == "unavailable" and "missing" in r["url"] for r in report["coverage"]["attempts"])
    assert any(r["status"] == "location_unverified" for r in report["coverage"]["booking_links"])
    # A subsequent run reuses website observations (including original timestamp).
    before = calls.count(SITE + "/details/12")
    next_report = engine.research(target)
    assert calls.count(SITE + "/details/12") == before
    assert any(r.get("cached") for r in next_report["coverage"]["attempts"])


def test_small_site_extracts_all_unique_eligible_pages_and_dedupes_repeated_layout_text():
    pages, _, web = fixture()
    pages[SITE + "/"] += '<a href="/unusual-details">Details</a>'
    pages[SITE + "/unusual-details"] = '<title>Useful Detail</title><nav>Book Services</nav><p>Distinctive published fact.</p><footer>Book Services</footer>'
    result = ResearchEngine(maps=Maps(), extractor=Extractor(), web=web,
                            cache=ResearchCache()).research(TARGET)
    assert any(row["url"] == SITE + "/unusual-details" and row["status"] == "retrieved"
               for row in result["coverage"]["attempts"])
    detail = __import__("backend.demo_research_web", fromlist=["Page"]).Page(pages[SITE + "/unusual-details"])
    assert detail.title == "Useful Detail"
    assert detail.text.count("Book Services") == 1
    assert detail.full_text.count("Book Services") == 2
    assert "Distinctive published fact." in detail.text


def test_legacy_windows_1252_page_punctuation_is_decoded_without_replacement():
    assert _decode_page_bytes(b"24 hours\x92 notice", "text/html") == "24 hours\u2019 notice"
    assert _decode_page_bytes(b"24 hours\x92 notice", "text/html; charset=ISO-8859-1") == "24 hours\u2019 notice"


def test_full_page_footer_anchor_reaches_policy_extractor_before_layout_dedupe():
    pages, _, web = fixture()
    pages[SITE + "/policies"] = (
        "<p>Cancel at least 24 hours in advance.</p>"
        "<footer><b>Example Salon</b> 12 Main Street Portland ME 04101</footer>"
    )

    class AnchorAwareExtractor:
        def extract(self, target, text, guard):
            guard()
            if "Cancel at least 24 hours" in text:
                assert target.get("_verified_source_branch_anchor") is True
                quote = "Cancel at least 24 hours in advance."
                return [observed_fact("policies", "", "cancellation", quote, quote)], {
                    "provider": "fixture", "status": "stop", "usage": {}}
            return [], {"provider": "fixture", "status": "stop", "usage": {}}

    target = TARGET.model_copy(update={"single_location_confirmed": False})
    report = ResearchEngine(maps=Maps(), extractor=AnchorAwareExtractor(), web=web,
                            cache=ResearchCache()).research(target)
    assert any(item["field"] == "cancellation" for item in report["facts"])
    branch_check = next(item for item in report["coverage"]["attempts"]
                        if item.get("kind") == "branch_check" and item.get("url") == SITE + "/policies")
    assert branch_check["status"] == "target_anchored"
    assert branch_check["full_visible_text"] is True


def test_policy_fact_without_branch_evidence_is_rejected_with_specific_reason():
    fact = observed_fact("policies", "", "cancellation", "Cancel at least 24 hours ahead.",
                         "Cancel at least 24 hours ahead.")
    assert grounding_rejection(fact, fact.quote, allow_uncertain=False, target_anchored=False) == "branch_scope_unverified"
    assert not grounded(fact, fact.quote, allow_uncertain=False, target_anchored=False)
    assert grounding_rejection(fact, fact.quote, allow_uncertain=False, target_anchored=True) is None


def test_large_site_uses_ai_inventory_and_keeps_obvious_menu_and_policy_pages():
    pages, _, web = fixture()
    pages[SITE + "/"] += '<a href="/hair">Hair</a><a href="/salon-policies/">Policies</a>'
    pages[SITE + "/hair"] = "<title>Hair Services and Prices</title><p>Hair services published.</p>"
    pages[SITE + "/salon-policies/"] = "<title>Salon Policies</title><p>Cancellation terms published.</p>"
    for i in range(60):
        pages[SITE + f"/extra/{i}"] = f"<title>Extra {i}</title><p>Extra catalog {i}</p>"
        pages[SITE + "/"] += f'<a href="/extra/{i}">Page {i}</a>'

    class RankingExtractor(Extractor):
        def __init__(self):
            self.prioritized = False
            self.seen = []

        def prioritize(self, target, inventory, guard):
            self.prioritized = True
            assert len(inventory) <= 100
            return [SITE + "/extra/42"], {"provider": "openrouter", "status": "stop", "usage": {}}

        def extract(self, target, text, guard):
            self.seen.append(text)
            return super().extract(target, text, guard)

    extractor = RankingExtractor()
    result = ResearchEngine(maps=Maps(), extractor=extractor, web=web, cache=ResearchCache(),
                            max_pages=130).research(TARGET)
    assert extractor.prioritized
    joined = "\n".join(extractor.seen)
    assert "Hair services published." in joined
    assert "Cancellation terms published." in joined
    assert "Extra catalog 42" in joined
    assert "Extra catalog 59" not in joined
    inventory = next(row for row in result["coverage"]["attempts"] if row.get("kind") == "inventory")
    assert inventory["eligible_unique_pages"] > 48 and inventory["pages_selected"] < inventory["eligible_unique_pages"]


def test_focused_research_only_expands_deferred_pages_when_gaps_remain(monkeypatch):
    pages, calls, web = fixture()
    pages[SITE + "/"] += '<a href="/information">Information</a>'
    pages[SITE + "/information"] = "<p>Extra information</p>"
    pages[SITE + "/sitemap.xml"] = ('<urlset><url><loc>' + SITE +
                                    '/services/color</loc></url></urlset>')
    pages[SITE + "/services/color"] = "<p>Color services</p>"
    engine = ResearchEngine(maps=Maps(), extractor=Extractor(), web=web, cache=ResearchCache())
    monkeypatch.setattr(engine, "_targeted_gaps", lambda: [])
    result = engine.research(TARGET)
    assert SITE + "/services/color" in calls
    assert SITE + "/information" not in calls
    stage = next(i for i, row in enumerate(result["coverage"]["attempts"])
                 if row.get("kind") == "staged_research")
    first_pass = [row for row in result["coverage"]["attempts"][:stage]
                  if row.get("kind") == "extraction"]
    assert len({row["url"] for row in first_pass}) <= 12
    assert SITE + "/information" in result["coverage"]["unvisited_urls"]
    assert any("complete site coverage is unverified" in warning for warning in result["coverage"]["limitations"])

    pages, calls, web = fixture()
    pages[SITE + "/"] += '<a href="/information">Information</a>'
    pages[SITE + "/information"] = "<p>Extra information</p>"
    engine = ResearchEngine(maps=Maps(), extractor=Extractor(), web=web, cache=ResearchCache())
    monkeypatch.setattr(engine, "_targeted_gaps", lambda: ["services.price"])
    result = engine.research(TARGET)
    assert SITE + "/information" in calls
    assert any(row.get("kind") == "staged_research" and row.get("status") == "expanded"
               for row in result["coverage"]["attempts"])


def test_photo_coverage_requires_an_unambiguous_match_for_each_staff_member():
    engine = ResearchEngine(maps=Maps(), extractor=Extractor(), cache=ResearchCache())
    engine.facts = Evidence()
    for name in ("Jane Doe", "Sam Hall"):
        engine.facts.add(observed_fact("staff", name, "name", name, name),
                         dict(origin="website", url=SITE, quote=name))
    engine.staff_photos = [dict(name="Jane Doe", image_url=SITE + "/jane.jpg")]
    assert "staff.photos" in engine._targeted_gaps()
    engine.staff_photos.append(dict(name="Sam Hall", image_url=SITE + "/sam.jpg"))
    assert "staff.photos" not in engine._targeted_gaps()
    engine.staff_photos.append(dict(name="Sam Hall", image_url=SITE + "/other.jpg"))
    assert "staff.photos" in engine._targeted_gaps()


def test_bei_capelli_fixture_research_covers_exact_menu_and_policy_sources():
    from backend.demo_research_facts import ResearchTarget

    website = "https://bei-capelli.example"
    services = [
        ("Signature Blowout", "$45–$105"), ("Head Spa", "$240"), ("Haircut", "$60–$195"),
        ("Retouch Color", "$140–$220"), ("All Over Color", "$160–$280"), ("Flash Highlight", "$120–$210"),
        ("Retouch Color & Cut", "$185–$280"), ("All Over Color & Cut", "$205–$340"),
        ("Flash Highlight & Cut", "$165–$275"), ("Partial Highlight", "$170–$305"),
        ("Full Highlight", "$225–$365"), ("Express Keratin", "$160–$235"),
        ("Partial Highlight & Cut", "$230–$390"), ("Full Highlight & Cut", "$285–$450"),
        ("Keratin Treatment", "$315–$475"),
    ]
    policy_lines = [
        "Cancel at least 24 hours before your appointment.",
        "Blow dries are $25.", "Haircuts are $25 for level 1 and $50 for level 2.",
        "Color is $50 for level 1 and $100 for level 2.",
        "No-show rebooking deposits are $50 for level 1 and $100 for level 2.",
        "Ana requires 50% payment and 48 hours notice.",
        "Arrivals more than 15 minutes late may need to be rescheduled.",
        "Keratin services or appointments over 3 hours may require a $100 deposit.",
        "Repeat cancellations may limit future booking; emergencies are reviewed individually.",
    ]
    service_text = "\n".join(f"{name} | {price}" for name, price in services)
    pages = {
        website + "/": '<h1>Bei Capelli</h1><p>300 Roundwood Drive, Scarborough, ME 04074</p>'
                         '<a href="/hair">Hair</a><a href="/salon-policies/">Salon Policies</a>',
        website + "/hair": f"<h1>Bei Capelli Hair services</h1><p>300 Roundwood Drive, Scarborough, ME 04074</p><pre>{service_text}</pre>"
                             "<p>Blow dries are $25.</p><p>Haircuts are $25 for level 1 and $50 for level 2.</p>"
                             "<p>Color is $50 for level 1 and $100 for level 2.</p>",
        website + "/salon-policies/": "<h1>Bei Capelli Salon Policies</h1><p>300 Roundwood Drive, Scarborough, ME 04074</p>"
                                      + "".join(f"<p>{line}</p>" for line in policy_lines),
        website + "/sitemap.xml": ("<urlset><url><loc>" + website + "/hair</loc></url><url><loc>"
                                   + website + "/salon-policies/</loc></url></urlset>"),
    }
    listing_row = {"placeId": "bei-capelli-fixture", "title": "Bei Capelli", "street": "300 Roundwood Drive",
                   "city": "Scarborough", "state": "Maine", "postalCode": "04074", "website": website,
                   "phone": "2075550100", "categoryName": "Hair salon"}

    class BeiCapelliMaps(Maps):
        def __init__(self):
            super().__init__([listing_row])

    class BeiCapelliExtractor(Extractor):
        def extract(self, target, text, guard):
            guard()
            facts = []
            for line in text.splitlines():
                for name, price in services:
                    if line.strip() == f"{name} | {price}":
                        facts.extend([observed_fact("services", name, "name", name, line),
                                      observed_fact("services", name, "price", price, line)])
                if line.strip() in policy_lines or line.strip() in {
                    "Blow dries are $25.", "Haircuts are $25 for level 1 and $50 for level 2.",
                    "Color is $50 for level 1 and $100 for level 2.",
                }:
                    field = ("cancellation" if "24 hours" in line else "deposit" if "deposit" in line
                             or "Ana" in line or "Keratin" in line else "lateness" if "late" in line
                             else "other")
                    facts.append(observed_fact("policies", "", field, line.strip(), line))
            return facts, {"provider": "fixture", "status": "stop", "usage": {}}

    def request(url):
        if url.endswith("/robots.txt"):
            return 404, {}, ""
        return (200, {"content-type": "text/xml" if url.endswith(".xml") else "text/html"}, pages[url]) if url in pages else (404, {}, "")

    target = ResearchTarget(name="Bei Capelli", website=website, street="300 Roundwood Drive",
        city="Scarborough", state="ME", zip="04074", website_confirmed=True)
    result = ResearchEngine(maps=BeiCapelliMaps(), extractor=BeiCapelliExtractor(),
        web=PublicWeb(request, pause=lambda _: None), cache=ResearchCache()).research(target)
    extracted = {(fact["entity"], option["value"])
                 for fact in result["facts"] if fact["area"] == "services" and fact["field"] == "price"
                 for option in fact["options"]}
    assert extracted == set(services), extracted
    assert any(row["url"] == website + "/hair" for row in result["coverage"]["attempts"])
    assert any(row["url"] == website + "/salon-policies/" for row in result["coverage"]["attempts"])
    policy_values = {option["value"] for fact in result["facts"] if fact["area"] == "policies"
                     for option in fact["options"]}
    assert set(policy_lines) <= policy_values
    assert "Blow dries are $25." in policy_values
    assert "Haircuts are $25 for level 1 and $50 for level 2." in policy_values
    assert "Color is $50 for level 1 and $100 for level 2." in policy_values
    assert any(row.get("kind") == "targeted_extraction" and row.get("status") == "retried"
               and row.get("missing_key", "").startswith("policies:")
               for row in result["coverage"]["attempts"])


def test_live_navigation_is_prioritized_over_sitemap_and_archive_posts():
    pages, calls, web = fixture()
    pages[SITE + "/sitemap.xml"] = (
        "<sitemapindex><sitemap><loc>" + SITE + "/post-sitemap.xml</loc></sitemap>"
        "<sitemap><loc>" + SITE + "/page-sitemap.xml</loc></sitemap></sitemapindex>")
    pages[SITE + "/post-sitemap.xml"] = "<urlset><url><loc>" + SITE + "/historic-team-story</loc></url></urlset>"
    pages[SITE + "/page-sitemap.xml"] = "<urlset><url><loc>" + SITE + "/services/archive-feature</loc></url></urlset>"
    pages[SITE + "/"] += '<a href="/updated-covid-19-appointment-protocols">Old policies</a>'
    engine = ResearchEngine(maps=Maps(), extractor=Extractor(), web=web, cache=ResearchCache(), max_pages=5)
    result = engine.research(TARGET)
    assert SITE + "/post-sitemap.xml" not in calls
    assert SITE + "/updated-covid-19-appointment-protocols" not in calls
    assert calls.index(SITE + "/services") < calls.index(SITE + "/team")
    assert SITE + "/services/archive-feature" in result["coverage"]["unvisited_urls"]


def test_multiple_same_name_locations_stop_before_site():
    _, calls, web = fixture()
    other = {**MAP_ROW, "placeId": "p2", "street": "38 Main Street", "phone": "2075550102"}
    target = ResearchTarget(name="Example Salon", city="Portland", state="ME")
    result = ResearchEngine(maps=Maps([MAP_ROW, other]), web=web, extractor=Extractor()).research(target)
    assert result["status"] == "needs_identity"
    assert len(result["questions"][0]["choices"]) == 2
    assert calls == []
    selected = target.model_copy(update={"place_id": "p2"})
    assert match_listing(selected, listing(other))[0] == "verified"
    assert match_listing(selected, listing(MAP_ROW))[0] == "conflict"


def test_other_city_does_not_match_even_on_same_domain():
    assert match_listing(TARGET, listing({**MAP_ROW, "city": "Bangor"}))[0] == "conflict"


def test_unconfigured_maps_and_confirmed_website_fallback():
    class Missing:
        def lookup(self, *args):
            raise SourceError("Apify token is not configured")
    _, calls, web = fixture()
    engine = ResearchEngine(maps=Missing(), web=web, extractor=Extractor(), cache=ResearchCache(), max_pages=2)
    assert engine.research(TARGET)["status"] == "needs_identity"
    assert not calls
    result = engine.research(TARGET.model_copy(update={"website_confirmed": True}))
    assert result["status"] == "partial"
    assert any("budget" in s.lower() for s in result["coverage"]["limitations"])


def test_research_cannot_run_before_claim_or_after_reset():
    store = Mock()
    row = {"id": 2, "demo_generation": 7, "demo_state": "ready"}
    def table(name):
        obj = Mock()
        obj.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [row]
        obj.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
        return obj
    store.table.side_effect = table
    build = Mock()
    with pytest.raises(ResearchStopped):
        research_demo(store, 7, TARGET, build_engine=build)
    build.assert_not_called()
    row["demo_state"] = "preparing"
    def engine(guard):
        guard()
        row["demo_generation"] = 8
        return SimpleNamespace(research=lambda target: guard())
    with pytest.raises(ResearchStopped):
        research_demo(store, 7, TARGET, build_engine=engine)


@pytest.mark.parametrize("raw,kind,minimum,maximum", [
    ("$50", "fixed", "50.00", "50.00"), ("$50+", "starting", "50.00", None),
    ("from $80", "starting", "80.00", None), ("$80–$120", "range", "80.00", "120.00"),
    ("Complimentary", "free", "0.00", "0.00"), ("On consultation", "quote", None, None),
    ("Unavailable", "unavailable", None, None),
])
def test_price_types(raw, kind, minimum, maximum):
    price = price_value(raw)
    assert (price["kind"], price["minimum"], price["maximum"]) == (kind, minimum, maximum)


def test_evidence_rejects_fabrication_and_unresolved_scope():
    text = "Haircut | $50"
    assert grounded(observed_fact("services", "Haircut", "price", "$50", text), text, True)
    assert not grounded(observed_fact("services", "Color", "price", "$50", text), text, True)
    assert not grounded(observed_fact("services", "Haircut", "price", "$70", text), text, True)
    assert not grounded(observed_fact("services", "Haircut", "price", "$50", text), text, False)
    assert not grounded(observed_fact("services", "Haircut", "price", "$50", text, scope="other"), text, True)
    assert not grounded(observed_fact("services", "Haircut", "price", "$5", text), text, True)
    assert not grounded(observed_fact("services", "Haircut", "price", "$50", "Haircut $50+"), "Haircut $50+", True)
    assert not grounded(observed_fact("services", "Haircut 1", "price", "$50", "Haircut 10 $50"), "Haircut 10 $50", True)


def test_human_confirmation_resolves_disagreement_without_erasing_evidence():
    evidence = Evidence()
    item = SuppliedFact(area="services", entity="Cut", field="price", value="$40")
    evidence.add(item, {"origin": "researched"})
    evidence.add(item.model_copy(update={"value": "$45"}), {"origin": "user-provided"})
    assert evidence.result()[0]["status"] == "conflict"
    evidence.add(item.model_copy(update={"value": "$45"}), {"origin": "user-confirmed"})
    result = evidence.result()[0]
    assert result["selected"] == "$45" and result["status"] == "confirmed" and len(result["options"]) == 2


def test_robots_wildcards_redirect_and_network_checks(monkeypatch):
    policy = RobotsPolicy("User-agent: *\nDisallow: /private/*\nAllow: /private/public$\n")
    assert not policy.can_fetch(SITE + "/private/a")
    assert policy.can_fetch(SITE + "/private/public")
    assert not policy.can_fetch(SITE + "/private/public/extra")
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **kw: [(None,None,None,None,("10.0.0.1",80))])
    with pytest.raises(SourceError):
        public_addresses("website.example.org", 80)
    with pytest.raises(SourceError):
        canonical("http://user:secret@website.example.org/")
    calls = []
    def request(url):
        calls.append(url)
        if url.endswith("robots.txt"):
            return 200, {}, "User-agent: *\nDisallow: /private/*"
        return 302, {"location": "/private/secret"}, ""
    web = PublicWeb(request, pause=lambda _: None)
    with pytest.raises(SourceError):
        web.fetch(SITE + "/", lambda url: domain(url) == domain(SITE))
    assert SITE + "/private/secret" not in calls


def test_maps_run_receipt_and_cache():
    http = Mock()
    def res(data):
        return SimpleNamespace(status_code=200, json=lambda: data)
    http.request.side_effect = [
        res({"data": {"id": "run", "status": "RUNNING"}}),
        res({"data": {"id": "run", "status": "SUCCEEDED", "defaultDatasetId": "dataset", "usageTotalUsd": 0.05}}),
        res([MAP_ROW, MAP_ROW]),
    ]
    provider = MapsProvider(token="synthetic", http=http, cache=ResearchCache())
    candidates, receipt = provider.lookup(TARGET, lambda: None)
    assert len(candidates) == 1 and receipt["usage_usd"] == 0.05
    payload = http.request.call_args_list[0].kwargs
    assert payload["json"]["maxReviews"] == 0 and payload["json"]["scrapeContacts"] is False
    assert payload["params"]["maxTotalChargeUsd"] == 0.50
    assert provider.lookup(TARGET, lambda: None)[1]["cached"]
    assert http.request.call_count == 3


def test_extraction_provider_contract_and_duplicate_cache():
    fact = observed_fact("services", "Haircut", "price", "$50", "Haircut $50")
    message = {"id": "response", "model": "test/routed-model", "usage": {"prompt_tokens": 20, "completion_tokens": 10},
               "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(
                   {"facts": [fact.model_dump()]})}}]}
    http = Mock()
    http.get.return_value = SimpleNamespace(status_code=200, json=lambda: {"data": {"workspace_id": RESEARCH_WORKSPACE}})
    http.post.return_value = SimpleNamespace(status_code=200, json=lambda: message)
    provider = OpenRouterExtractor(token="synthetic", http=http, cache=ResearchCache())
    target_with_anchor = {**TARGET.model_dump(), "_verified_source_branch_anchor": True}
    values, receipt = provider.extract(target_with_anchor, "Haircut $50", lambda: None)
    assert values == [fact] and receipt["usage"]["input_tokens"] == 20
    assert receipt["usage"]["output_tokens"] == 10 and receipt["model"] == "test/routed-model"
    request = http.post.call_args.kwargs["json"]
    assert request["model"] == RESEARCH_PRESET
    assert request["response_format"]["json_schema"]["strict"] is True
    assert request["messages"][0]["role"] == "system" and "source text only" in request["messages"][0]["content"]
    assert '"source_text_branch_anchor_verified": true' in request["messages"][1]["content"]
    assert "_verified_source_branch_anchor" not in request["messages"][1]["content"]
    assert http.post.call_args.args[0] == "https://openrouter.ai/api/v1/chat/completions"
    assert provider.extract(target_with_anchor, "Haircut $50", lambda: None)[1]["cached"]
    http.post.assert_called_once()
    http.get.assert_called_once()


def test_interior_image_review_uses_only_public_url_input_and_returns_broad_direction():
    http = Mock()
    http.get.return_value = SimpleNamespace(status_code=200, json=lambda: {"data": {"workspace_id": RESEARCH_WORKSPACE}})
    content = json.dumps({"results": [{"interior": True, "distinctive": True, "people_visible": False,
        "theme": "nature-inspired salon", "colors": "cream and pale wood", "ambience": "bright and airy"}]})
    http.post.return_value = SimpleNamespace(status_code=200, json=lambda: {
        "id": "image-review", "model": "test/vision-model", "usage": {"prompt_tokens": 12, "completion_tokens": 8},
        "choices": [{"finish_reason": "stop", "message": {"content": content}}]})
    provider = OpenRouterExtractor(token="synthetic", http=http, cache=ResearchCache())
    images, receipt = provider.review_interior_images([
        {"image_url": SITE + "/interior.jpg", "alt": "Salon interior"}], lambda: None)
    assert images[0]["distinctive"] is True and images[0]["people_visible"] is False
    assert receipt["image_review"] is True and receipt["cached"] is False
    payload = http.post.call_args.kwargs["json"]
    assert payload["messages"][0]["content"][1] == {
        "type": "image_url", "image_url": {"url": SITE + "/interior.jpg"}}


def test_extraction_requires_dedicated_workspace_key(monkeypatch):
    monkeypatch.delenv("NODEMERE_DEMO_OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "unrelated-key")
    http = Mock()
    provider = OpenRouterExtractor(http=http, cache=ResearchCache())
    with pytest.raises(SourceError, match="not configured"):
        provider.extract(TARGET.model_dump(), "Haircut $50", lambda: None)
    http.get.assert_not_called()
    http.post.assert_not_called()
    http.get.return_value = SimpleNamespace(status_code=200, json=lambda: {"data": {"workspace_id": "another"}})
    provider = OpenRouterExtractor(token="wrong-workspace", http=http, cache=ResearchCache())
    with pytest.raises(SourceError, match="does not verify"):
        provider.extract(TARGET.model_dump(), "Haircut $50", lambda: None)
    http.post.assert_not_called()


def test_openrouter_incomplete_or_invalid_result_is_not_cached():
    http = Mock()
    http.get.return_value = SimpleNamespace(status_code=200, json=lambda: {"data": {"workspace_id": RESEARCH_WORKSPACE}})
    http.post.side_effect = [
        SimpleNamespace(status_code=200, json=lambda: {"choices": [{"finish_reason": "length",
            "message": {"content": "{}"}}], "usage": {"prompt_tokens": 15}}),
        SimpleNamespace(status_code=200, json=lambda: {"choices": [{"finish_reason": "stop",
            "message": {"content": '{"facts":[{"wrong":"field"}]}'}}]}),
    ]
    provider = OpenRouterExtractor(token="synthetic", http=http, cache=ResearchCache())
    for _ in range(2):
        facts, receipt = provider.extract(TARGET.model_dump(), "Haircut $50", lambda: None)
        assert facts is None and not receipt["cached"]
    assert http.post.call_count == 2


def test_pdf_menu_and_hours_normalization():
    from reportlab.pdfgen import canvas
    from io import BytesIO
    file = BytesIO()
    pdf = canvas.Canvas(file)
    pdf.drawString(40, 700, "Haircut - $60")
    pdf.save()
    raw = file.getvalue()
    assert "Haircut - $60" in pdf_text(raw)
    def request(url):
        if url.endswith("robots.txt"):
            return 404, {}, ""
        return 200, {"content-type": "application/pdf"}, raw
    page = PublicWeb(request, pause=lambda _: None).fetch(SITE + "/price-list.pdf", lambda _: True)
    assert page.content_type == "text/plain" and "Haircut - $60" in page.body
    evidence = Evidence()
    evidence.add(SuppliedFact(area="operations", entity="Tue-Fri", field="weekly_hours", value="9am-5pm"),
                 {"origin": "researched"})
    evidence.add(SuppliedFact(area="operations", entity="Tuesday", field="weekly_hours", value="9:00 AM – 5:00 PM"),
                 {"origin": "researched"})
    assert len(evidence.result()) == 4
    assert all(r["status"] != "conflict" for r in evidence.result())
    assert duration_value("1 hour 30 minutes")["minutes"] == 90
    assert duration_value("30–60 minutes")["minutes"] is None


def test_booking_detail_link_is_scoped_to_venue():
    pages, calls, web = fixture()
    pages[BOOKING] += '<a href="/a/salon-example/services">Services</a><a href="/a/different-venue/services">More services</a>'
    pages[BOOKING + "/services"] = "<p>Haircut Premium | $50</p>"
    report = ResearchEngine(maps=Maps(), web=web, extractor=Extractor(), cache=ResearchCache()).research(TARGET)
    assert "https://www.fresha.com/a/different-venue/services" not in calls
    assert BOOKING + "/services" in calls
    assert any(r["entity"] == "Haircut Premium" for r in report["facts"])


def test_actor_failure_is_visible_and_never_cached():
    http = Mock()
    http.request.return_value = SimpleNamespace(status_code=200, json=lambda: {
        "data": {"id": "failed", "status": "FAILED", "usageTotalUsd": 0.02}})
    provider = MapsProvider(token="synthetic", http=http, cache=ResearchCache())
    for _ in range(2):
        rows, receipt = provider.lookup(TARGET, lambda: None)
        assert rows == [] and receipt["status"] == "FAILED" and not receipt["cached"]
    assert http.request.call_count == 2


def test_dedicated_booking_subdomain_can_verify_contact_page():
    website = "https://example-salon.glossgenius.com"
    services = website + "/services"
    pages = {services: '<a href="/contact">Contact</a><p>Haircut A | $65</p>',
             website + "/contact": "<p>Example Salon 12 Main Street Portland ME</p>"}
    def request(url):
        if url.endswith("robots.txt"):
            return 404, {}, ""
        return (200, {"content-type": "text/html"}, pages[url]) if url in pages else (404, {}, "")
    target = TARGET.model_copy(update={"website": services, "website_confirmed": True})
    mapped = {**MAP_ROW, "website": website}
    # The verified root site is the source; a direct services URL must match
    # its venue domain. The root fixture can link to its published services page.
    pages[website + "/"] = '<a href="/contact">Contact</a><a href="/services">Services</a>'
    engine = ResearchEngine(maps=Maps([mapped]), extractor=Extractor(), web=PublicWeb(request, pause=lambda _: None),
                            cache=ResearchCache())
    result = engine.research(target)
    assert result["coverage"]["booking_links"][0]["status"] == "verified"
    assert result["coverage"]["booking_links"][0]["identity_url"] == website + "/contact"
    assert any(r["entity"] == "Haircut A" for r in result["facts"])


def test_ambiguous_website_scope_is_not_promoted_to_branch_fact():
    matched = MAP_ROW
    other = {**MAP_ROW, "placeId": "p2", "city": "Bangor", "street": "78 Pine Street", "phone": "2075550123"}
    pages, _, web = fixture()
    pages[SITE + "/services"] = "<p>Example Salon 12 Main Street and 78 Pine Street</p><p>Haircut Wrong | $50</p>"
    target = TARGET.model_copy(update={"single_location_confirmed": False})
    result = ResearchEngine(maps=Maps([matched, other]), extractor=Extractor(), web=web,
                            cache=ResearchCache()).research(target)
    assert not any(r["entity"] == "Haircut Wrong" for r in result["facts"])
    assert any("location evidence" in reason for reason in result["coverage"]["limitations"])


def test_cache_entry_size_and_unknown_provider_cost():
    cache = ResearchCache(max_bytes=500)
    cache.get_or_load("a", lambda: "x" * 200)
    assert "a" not in cache.entries
    from backend.demo_research_providers import ProviderFailure
    http = Mock()
    http.request.side_effect = __import__("requests").Timeout()
    with pytest.raises(ProviderFailure) as caught:
        MapsProvider(token="synthetic", http=http, cache=cache).lookup(TARGET, lambda: None)
    assert caught.value.receipt["usage_usd"] is None
