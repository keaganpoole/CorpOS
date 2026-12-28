"""Phase 2: evidence-based research for a single prospect.

The production entry point accepts only a claimed demo generation. The research
result is data for subsequent phases, and never writes business records.
"""
from collections import Counter, deque
from itertools import islice
import hashlib
import json
import re
import time
from urllib.parse import urljoin, urlsplit

from .demo import PreparationStopped as ResearchStopped, claimed_demo
from .demo_research_facts import (Evidence, Fact, ResearchTarget, SuppliedFact, FIELDS,
                                  folded, match_listing, phone_key, street_key)
from .demo_staff_photos import candidates as staff_candidates, match as match_photos, MAX_CANDIDATES
from .demo_research_providers import MapsProvider, OpenRouterExtractor, ProviderFailure, SOURCE_CACHE, cache_key
from .demo_research_web import (Page, PublicWeb, SourceError, booking_platform, canonical,
                               domain, observed_now, sitemap_links)

RELEVANT = re.compile(r"servic|pric|menu|treat|team|staff|stylist|artist|provider|about|contact|location|hours|"
                      r"polic|faq|book|appoint|salon|specialt|hair|color|colour|nail|spa|facial|lash|brow|"
                      r"massage|cut|wax|consult|extension|bridal|our.story|meet|portfolio|barber|"
                      r"roof|siding|windows?|gutters?|exterior|remodel|inspection|estimate|warrant|crew|leadership", re.I)
BOOKING_LABEL = re.compile(r"\b(book(?:ing)?|schedule|appointments?)\b", re.I)
EXCLUDED = re.compile(r"(?:^|[/_.-])(?:cart|checkout|login|logout|sign[-_]?in|register|account|payment|"
                      r"subscribe|unsubscribe|reserve|confirm|cancel|reschedule|careers?|jobs?|reviews?|"
                      r"testimonials?|blog|news|shop|products?|gift[-_]?card|privacy|cookies?|admin|api)"
                      r"(?:$|[/_.-])", re.I)
ARCHIVE = re.compile(r"/(?:20\d{2}/\d{1,2}/|(?:post|category|tag|author|news|blog|archive)(?:-sitemap|/))"
                     r"|(?:^|[-/])(?:covid|pandemic|catwalk|press-release|event-recap)(?:[-/]|$)", re.I)
FILE = re.compile(r"\.(?:jpg|jpeg|png|gif|webp|svg|ico|css|js|zip|mp[34]|woff2?)$", re.I)
DOCUMENT = re.compile(r"\.docx?$", re.I)
SENSITIVE_QUERY = re.compile(r"(?:^|[?&])(?:token|session|key|password|auth|signature|email|customer|patient|"
                             r"appointmentId|order|action|redirect|confirm|cancel|reserve|checkout)[\w-]*=", re.I)


class BudgetExceeded(Exception):
    pass


def eligible(url):
    parsed = urlsplit(url)
    return not (EXCLUDED.search(parsed.path) or ARCHIVE.search(parsed.path)
                or FILE.search(parsed.path) or SENSITIVE_QUERY.search("?" + parsed.query))


def source(origin, url, observed_at, quote, **extra):
    return {"origin": origin, "url": url, "observed_at": observed_at, "quote": quote, **extra}


def target_matches_page(target, text):
    """Independent booking-page match requires a name and actual branch anchor."""
    normalized = folded(text)
    name = folded(target["name"])
    street = street_key(target.get("street"))
    address_match = bool(street and street in street_key(text))
    phone = phone_key(target.get("phone"))
    phones = [phone_key(match) for match in re.findall(r"(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}", text)]
    return bool(name and name in normalized and (address_match or (phone and phone in phones)))


def selected_json(value):
    """Discard reviews, booking availability and unrelated schema metadata."""
    excluded = {"review", "reviews", "reviewbody", "aggregaterating", "rating", "potentialaction", "image",
                "photo", "availability", "sameas", "@context"}
    if isinstance(value, dict):
        if "review" in str(value.get("@type", "")).lower():
            return {}
        return {k: selected_json(v) for k, v in value.items() if k.lower() not in excluded}
    if isinstance(value, list):
        return [selected_json(item) for item in value]
    return value


def page_text(page):
    structured = [json.dumps(selected_json(item), ensure_ascii=False) for item in page.structured]
    # Preserve independently published short lines and structured catalog text.
    return "\n".join([page.text, *structured])


def slices(text, size=10000):
    """Overlapping chunks keep price/name pairs near boundaries without dropping text."""
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = text.rfind("\n", start + size // 2, end)
            if boundary > start:
                end = boundary
        yield text[start:end]
        if end == len(text):
            break
        start = max(start + 1, end - 900)


def _focused_excerpt(text, pattern, *, max_chars):
    """Keep matching evidence lines with one line of context under a strict cap."""
    lines = text.splitlines()
    chosen = set()
    for index, line in enumerate(lines):
        if pattern.search(line):
            chosen.update(range(max(0, index - 1), min(len(lines), index + 2)))
    parts, used = [], 0
    for index in sorted(chosen):
        line = lines[index].strip()
        if not line:
            continue
        if used + len(line) + 1 > max_chars:
            break
        parts.append(line)
        used += len(line) + 1
    return "\n".join(parts)


def grounding_rejection(fact, text, allow_uncertain, target_anchored=False):
    def normalize(value):
        return " ".join(value.split()).casefold()
    def verbatim(value, excerpt):
        token = normalize(value)
        if not token:
            return None
        pattern = (r"(?<!\w)" if token[0].isalnum() else "") + re.escape(token)
        if token[-1].isalnum():
            pattern += r"(?!\w)"
        if token[-1].isdigit():
            pattern += r"(?![.,]\d)"
        return re.search(pattern, excerpt)
    quote = normalize(fact.quote)
    value_match = verbatim(fact.value, quote)
    if not quote or quote not in normalize(text) or not value_match:
        return "quote_or_value_not_verbatim"
    if fact.field not in FIELDS[fact.area]:
        return "field_not_allowed"
    if fact.scope == "other":
        return "other_location_scope"
    if not (allow_uncertain or (target_anchored and fact.scope == "target")
            or (fact.scope == "shared" and re.search(
                r"\b(?:all|every|both|each) (?:of our )?(?:locations|salons|branches)\b", quote))):
        return "branch_scope_unverified"
    # Values may be repeated on unrelated menu rows. Require entity/variant
    # attribution in the supporting excerpt rather than validating price alone.
    if fact.area in {"services", "staff", "faqs"}:
        if not verbatim(fact.entity, quote):
            return "entity_not_attributed"
    if fact.variant and not verbatim(fact.variant, quote):
        return "variant_not_attributed"
    if fact.area == "services" and fact.field == "price":
        before, after = quote[:value_match.start()], quote[value_match.end():]
        # A bare number inside a published range or starting price is not a
        # fixed price. Retain the whole qualifying phrase or leave for review.
        if (re.search(r"(?:\bfrom|\bstarting(?: at)?|\bto|\d\s*[-–—]|[$€£])\s*$", before)
                or re.match(r"\s*(?:\+|and up\b|[-–—]\s*[$€£]?\d|to\s*[$€£]?\d)", after)):
            return "price_context_incomplete"
    return None


def grounded(fact, text, allow_uncertain, target_anchored=False):
    return grounding_rejection(fact, text, allow_uncertain, target_anchored) is None


class ResearchEngine:
    def __init__(self, *, maps=None, extractor=None, web=None, cache=SOURCE_CACHE,
                 max_pages=150, max_sitemaps=12, max_chunks=160, max_seconds=900, guard=lambda: None):
        self.maps = maps or MapsProvider()
        self.extractor = extractor or OpenRouterExtractor()
        self.web = web or PublicWeb()
        self.cache = cache
        self.max_pages, self.max_sitemaps, self.max_chunks = max_pages, max_sitemaps, max_chunks
        self.max_seconds = max_seconds
        self.authority_check = guard

    def research(self, target: ResearchTarget):
        # Per-run state. The cache retains only public observations, never the
        # assembled report or supplied information.
        self.start = time.monotonic()
        self.attempts, self.receipts, self.questions, self.booking_links = [], [], [], []
        self.unvisited = []
        self.staff_photos = []
        self.interior_image_candidates = []
        self.seen_interior_image_urls = set()
        self.interior_image_direction = None
        self.facts = Evidence()
        self.chunk_count = 0
        self.web.requests = 0
        self.cutoff = []
        self.web.guard = self.check
        self.check()
        target_data = target.model_dump(exclude={"supplied"})
        self._add_supplied(target)
        candidates = []
        try:
            rows, receipt = self.maps.lookup(target, self.check)
            self.receipts.append(receipt)
            if receipt.get("status") != "SUCCEEDED":
                self.cutoff.append("Maps run did not succeed")
            for row in rows:
                status, matches, conflicts = match_listing(target, row)
                candidates.append({**row, "match": status, "matches": matches, "conflicts": conflicts})
        except (SourceError, BudgetExceeded) as error:
            if isinstance(error, ProviderFailure):
                self.receipts.append(error.receipt)
            self.cutoff.append(str(error))
        verified = [row for row in candidates if row["match"] == "verified"]
        # Multiple matches on city/state or a possible second branch require an
        # exact address, phone, or selected listing identifier before crawling.
        possible = [r for r in candidates if r["match"] == "possible" and "name" in r["matches"]]
        strong = bool(verified and any(x in verified[0]["matches"] for x in ("place_id", "street", "phone")))
        ambiguous = len(verified) > 1 or bool(verified and possible and not strong)
        if ambiguous:
            self.questions.append({"kind": "identity", "message": "Which exact business location should be researched?",
                                   "choices": verified + possible})
            return self.finish(target_data, candidates, "needs_identity")
        if verified:
            chosen = verified[0]
            for key, value in chosen.items():
                if key in target_data and value and not target_data[key]:
                    target_data[key] = value
            self._add_listing(chosen, receipt["observed_at"])
            website = chosen["website"] or (target.website if target.website_confirmed else "")
            target_data["other_locations"] = [
                {k: row[k] for k in ("name", "street", "city", "state", "phone")}
                for row in candidates if row["place_id"] != chosen["place_id"] and row["street"]
            ]
        elif target.website_confirmed and target.website and not any(r["match"] != "unrelated" and
                "name" in r["matches"] for r in candidates) and (
                target.single_location_confirmed or (target.city and target.state and (target.street or target.phone))):
            website = target.website
        elif target.website_confirmed and target.website and target.place_id and not candidates:
            website = target.website
        else:
            self.questions.append({"kind": "identity", "message": "Confirm the exact location and official website or select its listing ID.",
                                   "choices": [r for r in candidates if r["match"] != "unrelated"]})
            return self.finish(target_data, candidates, "needs_identity")
        if not website:
            self.questions.append({"kind": "identity", "message": "What is this location's official website?"})
            return self.finish(target_data, candidates, "partial")
        try:
            website = canonical(website if "://" in website else "https://" + website)
            if not eligible(website):
                raise SourceError("An official business website or public venue profile is required")
            target_data["website"] = website
            if booking_platform(website):
                self.booking_links.append({"url": website, "linked_from": None,
                                           "platform": booking_platform(website), "status": "pending"})
                self._booking_sources(target_data)
            else:
                self._crawl(website, target_data)
        except (SourceError, BudgetExceeded) as error:
            self.cutoff.append(str(error))
        self.check_authority()
        return self.finish(target_data, candidates, "researched")

    def check_authority(self):
        self.authority_check()

    def check(self):
        self.check_authority()
        if time.monotonic() - self.start > self.max_seconds:
            raise BudgetExceeded("Research time budget reached; coverage is incomplete")

    def _add_supplied(self, target):
        timestamp = observed_now()
        for field in ("name", "website", "phone", "street", "city", "state", "zip"):
            if value := getattr(target, field):
                fact = SuppliedFact(area="identity", field=field, value=value,
                                    confirmed=field == "website" and target.website_confirmed)
                self.facts.add(fact, source("user-confirmed" if fact.confirmed else "user-provided", None, timestamp, value))
        for fact in target.supplied:
            self.facts.add(fact, source("user-confirmed" if fact.confirmed else "user-provided", None, timestamp, fact.value))

    def _add_listing(self, row, timestamp):
        for field in ("name", "website", "phone", "street", "city", "state", "zip", "industry", "timezone"):
            if value := row.get(field):
                fact = SuppliedFact(area="identity", field=field, value=value)
                self.facts.add(fact, source("researched", row["url"], timestamp, value, provider="maps"))
        for day in row.get("weekly_hours") or []:
            if isinstance(day, dict) and day.get("day") and day.get("hours"):
                fact = SuppliedFact(area="operations", entity=str(day["day"]), field="weekly_hours", value=str(day["hours"]))
                self.facts.add(fact, source("researched", row["url"], timestamp, json.dumps(day), provider="maps"))

    def _fetch(self, url, allowed):
        self.check()
        # Recheck source access policy even on a cache hit. The stored response
        # carries its original observation timestamp and its redirect target.
        self.web.policy(url)
        page, cached = self.cache.get_or_load(cache_key("website", url), lambda: self.web.fetch(url, allowed))
        if not allowed(page.url):
            raise SourceError("Cached redirect outside verified source")
        self.web.policy(page.url)
        return page, cached

    def _sitemaps(self, website, allowed):
        _, declared = self.web.policy(website)
        origin = f"{urlsplit(website).scheme}://{urlsplit(website).netloc}"
        queue = deque(declared or [origin + "/sitemap.xml"])
        seen, pages = set(), []
        while queue and len(seen) < self.max_sitemaps:
            self.check()
            url = queue.popleft()
            try:
                url = canonical(url)
                if url in seen or not allowed(url):
                    continue
                seen.add(url)
                page, cached = self._fetch(url, allowed)
                kind, links = sitemap_links(page.body)
                self.attempts.append({"url": url, "kind": "sitemap", "status": "retrieved", "cached": cached,
                                      "observed_at": page.observed_at})
                for link in links:
                    try:
                        link = canonical(link)
                    except SourceError:
                        continue
                    if not allowed(link):
                        continue
                    if kind == "sitemapindex":
                        queue.append(link)
                    elif eligible(link):
                        pages.append(link)
            except SourceError as error:
                self.attempts.append({"url": url, "kind": "sitemap", "status": "unavailable", "reason": str(error)})
        if queue:
            self.cutoff.append("Sitemap traversal budget reached")
        return pages

    def _crawl(self, website, target):
        official_host = domain(website)
        allowed = lambda url: domain(url) == official_host and eligible(url)
        queue = deque([(website, True)])
        priority_sitemap = deque()
        sitemap_queue = deque()
        try:
            for url in self._sitemaps(website, allowed):
                (priority_sitemap if RELEVANT.search(urlsplit(url).path) else sitemap_queue).append((url, True))
        except SourceError as error:
            self.cutoff.append(str(error))
        seen, bodies, booking = set(), {}, {}
        pages = []
        initial_checked = False
        extracted = set()
        while (queue or priority_sitemap or sitemap_queue) and len(seen) < self.max_pages:
            self.check()
            if not queue and not priority_sitemap and not initial_checked:
                # Assess actual extracted facts before fetching lower-priority
                # pages. Relevant hubs and their detail links remain in queue.
                initial_checked = True
                # Keep the first assessment bounded; the remaining discovered
                # pages still go through normal selection and extraction below.
                for item in pages[:12]:
                    self._extract(item["text"], item["response"], target, "website", item["single"],
                                  target_anchored=item["target_anchored"])
                    extracted.add(item["url"])
                gaps = self._targeted_gaps()
                self.attempts.append({"url": website, "kind": "staged_research", "status": "expanded" if gaps else "focused_pass",
                                      "missing": gaps, "deferred_pages": len(sitemap_queue)})
                if not gaps:
                    if sitemap_queue:
                        self.cutoff.append("Lower-priority pages were not checked; complete site coverage is unverified")
                        self.unvisited.extend(dict.fromkeys(url for url, _ in sitemap_queue if url not in seen))
                    break
            url, hub = (queue if queue else priority_sitemap if priority_sitemap else sitemap_queue).popleft()
            if url in seen or not allowed(url):
                continue
            seen.add(url)
            if DOCUMENT.search(urlsplit(url).path):
                self.attempts.append({"url": url, "kind": "document", "status": "unavailable",
                                      "reason": "Document requires manual review"})
                self.cutoff.append("A linked document requires manual review")
                continue
            try:
                response, cached = self._fetch(url, allowed)
                seen.add(response.url)
                page = Page(response.body) if response.content_type != "text/plain" else None
                text = page_text(page) if page else response.body
                # Location checks use every extracted visible line before exact
                # duplicate-layout cleanup and before any focused excerpt/chunk.
                branch_check_text = ("\n".join([page.full_text, *(
                    json.dumps(selected_json(item), ensure_ascii=False) for item in page.structured
                )]) if page else response.body)
                digest = hashlib.sha256(text.encode()).hexdigest()
                self.attempts.append({"url": url, "final_url": response.url, "kind": "website",
                                      "status": "duplicate" if digest in bodies else "retrieved",
                                      "cached": cached, "observed_at": response.observed_at,
                                      **({"duplicate_of": bodies[digest]} if digest in bodies else {})})
                for href, label in (page.links if page else []):
                    try:
                        link = canonical(urljoin(response.url, href))
                    except SourceError:
                        continue
                    if not eligible(link):
                        continue
                    if (booking_platform(link) or BOOKING_LABEL.search(label)) and domain(link) != official_host:
                        booking.setdefault(link, response.url)
                    elif allowed(link) and link not in seen:
                        relevant = bool(RELEVANT.search(urlsplit(link).path + " " + label))
                        # Crawl child detail pages even when slugs are only a
                        # stylist's name or an opaque service ID.
                        is_home = urlsplit(response.url).path.rstrip("/") == ""
                        if relevant or (hub and not is_home and label.strip()):
                            queue.append((link, relevant))
                        elif is_home and label.strip():
                            sitemap_queue.append((link, False))
                if digest not in bodies:
                    bodies[digest] = response.url
                    if page:
                        for image_url, alt in page.images:
                            if len(self.interior_image_candidates) >= 80:
                                break
                            if re.search(r"portrait|headshot|face|selfie|team|staff|person|people|stylist", alt, re.I):
                                continue
                            try:
                                image_url = canonical(urljoin(response.url, image_url))
                            except SourceError:
                                continue
                            if domain(image_url) != official_host or urlsplit(image_url).scheme != "https":
                                continue
                            if image_url in self.seen_interior_image_urls:
                                continue
                            self.seen_interior_image_urls.add(image_url)
                            self.interior_image_candidates.append({"image_url": image_url,
                                "source_page": response.url, "alt": alt[:160],
                                "status": "candidate_requires_visual_review"})
                    other_branch = any(r.get("street") and street_key(r["street"]) in street_key(branch_check_text)
                                       for r in target.get("other_locations", []))
                    single = bool(target["single_location_confirmed"]) and not other_branch
                    location_anchored = target_matches_page(target, branch_check_text) and not other_branch
                    self.attempts.append({"url": response.url, "kind": "branch_check",
                                          "status": "target_anchored" if location_anchored else "unanchored",
                                          "full_visible_text": True, "other_branch_present": other_branch})
                    if page and (single or location_anchored) and len(self.staff_photos) < MAX_CANDIDATES:
                        remaining = MAX_CANDIDATES - len(self.staff_photos)
                        self.staff_photos.extend(islice(staff_candidates(response), remaining))
                    pages.append({"url": response.url, "title": page.title if page else "",
                                  "excerpt": page.excerpt if page else " ".join(text.split())[:420],
                                  "text": text, "response": response, "single": single,
                                  "target_anchored": location_anchored})
            except SourceError as error:
                self.attempts.append({"url": url, "kind": "website", "status": "unavailable", "reason": str(error)})
                self.cutoff.append("Official website coverage is incomplete")
        remaining = [*queue, *priority_sitemap, *sitemap_queue]
        if any(url not in seen for url, _ in remaining) and len(seen) >= self.max_pages:
            self.cutoff.append("Website page budget reached; relevant URLs remain")
            self.unvisited.extend(dict.fromkeys(url for url, _ in remaining if url not in seen))
        self._review_interior_images()
        # Small sites are fully extracted. Larger sites use a bounded page
        # inventory, model ranking, and an unconditional set of operational pages.
        if len(pages) <= 48:
            selected_pages = pages
        else:
            mandatory = re.compile(r"service|hair|menu|price|policy|hour|staff|team|stylist|about|contact|location|"
                                   r"roof|siding|windows?|gutters?|exterior|inspection|estimate|warrant|crew", re.I)
            inventory = [{k: page[k] for k in ("url", "title", "excerpt")} for page in pages[:100]]
            must_keep = [page for page in pages if mandatory.search(page["url"] + " " + page["title"])]
            ranked_urls = []
            prioritize = getattr(self.extractor, "prioritize", None)
            if prioritize:
                try:
                    ranked_urls, receipt = prioritize(target, inventory, self.check)
                    self.receipts.append(receipt)
                except SourceError as error:
                    if isinstance(error, ProviderFailure):
                        self.receipts.append(error.receipt)
                    self.cutoff.append("AI page prioritization failed; bounded local ranking used")
            rank = {url: i for i, url in enumerate(ranked_urls or [])}
            pages_by_url = {page["url"]: page for page in pages}
            local = sorted((page for page in pages if page not in must_keep),
                           key=lambda page: (rank.get(page["url"], 10_000),
                                             -len(page["excerpt"]), page["url"]))
            chosen = list(must_keep)
            chosen.extend(page for page in local if page["url"] not in {p["url"] for p in chosen}
                          and len(chosen) < max(48, len(must_keep) + 24))
            selected_pages = [pages_by_url[page["url"]] for page in chosen]
            if len(selected_pages) < len(pages):
                self.cutoff.append("Some discovered pages were not extracted; complete site coverage is unverified")
            self.attempts.append({"url": website, "kind": "inventory", "status": "prioritized",
                                  "eligible_unique_pages": len(pages), "pages_selected": len(selected_pages),
                                  "mandatory_operational_pages": len(must_keep)})
        for page in selected_pages:
            if page["url"] not in extracted:
                self._extract(page["text"], page["response"], target, "website", page["single"],
                              target_anchored=page["target_anchored"])
        gaps = self._targeted_gaps()
        if gaps:
            keyword_sets = {
                "services.name": re.compile(r"service|roof|siding|window|gutter|inspection|estimate|remodel", re.I),
                "services.price": re.compile(r"service|price|menu|\$|keratin|haircut|blowout|color|highlight|"
                                             r"roof|siding|window|estimate|quote", re.I),
                "policies.cancellation": re.compile(r"cancel|deposit|no.?show|late|emergency|rebook|refund|appointment", re.I),
                "policies.booking_terms": re.compile(r"deposit|no.?show|late|emergency|rebook|refund|payment|consult|appointment|cancel", re.I),
                "policies.emergency": re.compile(r"emergenc|unforeseen|accommodat", re.I),
                "policies.repeat_cancellation": re.compile(r"repeat cancellations?|frequent(?:ly)? cancels?|repeated cancellations?", re.I),
                "operations.weekly_hours": re.compile(r"hour|open|closed|monday|tuesday|wednesday|thursday|friday|saturday|sunday", re.I),
                "staff.name": re.compile(r"team|staff|stylist|owner|about|our people|crew|leadership", re.I),
            }
            targeted_urls = set()
            for gap in gaps:
                if gap == "staff.photos":
                    # Images are matched from HTML, not paid text extraction.
                    continue
                pattern = (keyword_sets.get(gap) or keyword_sets["policies.booking_terms"] if gap.startswith("policies:")
                           else keyword_sets.get(gap))
                promising = sorted(selected_pages, key=lambda page: (
                    not bool(pattern and pattern.search(page["url"] + " " + page["title"])),
                    -sum(1 for line in page["text"].splitlines() if pattern and pattern.search(line)),
                    page["url"]))
                for page in promising:
                    if page["url"] in targeted_urls:
                        continue
                    if not (pattern and pattern.search(page["url"] + " " + page["title"] + " " + page["text"])):
                        break
                    targeted_urls.add(page["url"])
                    focus_text = _focused_excerpt(page["text"], pattern, max_chars=9000)
                    self._extract(focus_text, page["response"], target, "website", page["single"],
                                  target_anchored=page["target_anchored"], focus=gap)
                    self.attempts.append({"url": page["url"], "kind": "targeted_extraction",
                                          "status": "retried", "missing_key": gap})
                    break
                else:
                    self.attempts.append({"url": website, "kind": "targeted_extraction",
                                          "status": "no_promising_source", "missing_key": gap})
        for link, linked_from in booking.items():
            self.booking_links.append({"url": link, "linked_from": linked_from, "platform": booking_platform(link) or "external",
                                       "status": "pending"})
        self._booking_sources(target)

    def _booking_sources(self, target):
        for item in self.booking_links[:15]:
            self.check()
            link = item["url"]
            # No marketplace searches or booking actions. Only the official
            # site's exact linked venue and same-domain redirects.
            try:
                response, cached = self._fetch(link, lambda url: domain(url) == domain(link) and eligible(url))
                page = Page(response.body) if response.content_type != "text/plain" else None
                text = page_text(page) if page else response.body
                verified_text = text
                # GlossGenius hosts each venue on its own subdomain. Public
                # services pages often omit the street address shown on Contact.
                host = urlsplit(response.url).hostname
                separate_venue = bool(host and host.endswith(".glossgenius.com") and host != "www.glossgenius.com")
                if separate_venue and not target_matches_page(target, verified_text) and page:
                    for href, label in page.links:
                        try:
                            contact = canonical(urljoin(response.url, href))
                            if domain(contact) != domain(response.url) or urlsplit(contact).path.rstrip("/") not in {"/contact", "/about"}:
                                continue
                            profile, reused = self._fetch(contact, lambda url: domain(url) == domain(response.url) and eligible(url))
                            detail = page_text(Page(profile.body))
                            self.attempts.append({"url": contact, "kind": "booking_identity", "status": "retrieved",
                                                  "observed_at": profile.observed_at, "cached": reused})
                            if target_matches_page(target, detail):
                                verified_text = detail
                                item["identity_url"] = profile.url
                                break
                        except SourceError:
                            continue
                if not target_matches_page(target, verified_text) or any(
                        r.get("street") and street_key(r["street"]) in street_key(text + " " + verified_text)
                        for r in target.get("other_locations", [])):
                    item["status"] = "location_unverified"
                    self.questions.append({"kind": "booking_location", "message": "Confirm the linked booking location before using its catalog.", "url": link})
                    continue
                item.update(status="verified", observed_at=response.observed_at, final_url=response.url, cached=cached)
                self._extract(text, response, target, "booking", True)
                # Only follow related catalog links within the verified venue's
                # URL namespace. A marketplace root never establishes a venue.
                parsed = urlsplit(response.url)
                root = "" if separate_venue else parsed.path.rstrip("/")
                allowed = lambda url: (domain(url) == domain(link) and eligible(url)
                                       and (urlsplit(url).path == root or urlsplit(url).path.startswith(root + "/")))
                catalog_count = 0
                seen = {response.url}
                queue = deque([(response.url, page)])
                while queue and catalog_count < 20:
                    base, current = queue.popleft()
                    for href, label in (current.links if current else []):
                        try:
                            child = canonical(urljoin(base, href))
                        except SourceError:
                            continue
                        if (child in seen or not allowed(child) or not RELEVANT.search(urlsplit(child).path + " " + label)
                                or (not root and not separate_venue)):
                            continue
                        seen.add(child)
                        catalog_count += 1
                        try:
                            sub, reused = self._fetch(child, allowed)
                            detail = Page(sub.body) if sub.content_type != "text/plain" else None
                            detail_text = page_text(detail) if detail else sub.body
                            self.attempts.append({"url": child, "kind": "booking", "status": "retrieved",
                                                  "observed_at": sub.observed_at, "cached": reused})
                            self._extract(detail_text, sub, target, "booking", True)
                            queue.append((sub.url, detail))
                        except SourceError as error:
                            self.attempts.append({"url": child, "kind": "booking", "status": "unavailable", "reason": str(error)})
                            self.cutoff.append("Booking catalog coverage is incomplete")
                        if catalog_count >= 20:
                            self.cutoff.append("Booking catalog page budget reached")
                            break
                if not catalog_count and not re.search(r"\$|\bprice\b|\bservice\b", text, re.I):
                    item["status"] = "catalog_unavailable"
            except SourceError as error:
                item.update(status="unavailable", reason=str(error))
        if len(self.booking_links) > 15:
            self.cutoff.append("Booking URL budget reached")
        if any(r["status"] != "verified" for r in self.booking_links):
            self.cutoff.append("Booking sources require review; no specialized actor is approved")

    def _review_interior_images(self):
        if not self.interior_image_candidates:
            self.attempts.append({"kind": "interior_image_review", "status": "no_candidates"})
            return
        reviewer = getattr(self.extractor, "review_interior_images", None)
        if not reviewer:
            self.attempts.append({"kind": "interior_image_review", "status": "unavailable"})
            self.cutoff.append("Public interior images could not be visually reviewed")
            return
        try:
            interior_words = re.compile(r"interior|salon|studio|reception|atmosphere|space|lobby|spa|room|shampoo", re.I)
            excluded_words = re.compile(r"logo|award|magazine|icon|avatar|profile|headshot|face|review|instagram|portrait|favicon|social", re.I)
            def image_rank(candidate):
                text = candidate["alt"] + " " + urlsplit(candidate["image_url"]).path.rsplit("/", 1)[-1]
                score = 3 * len(interior_words.findall(text)) - 8 * len(excluded_words.findall(text))
                if re.search(r"-\d{2,4}x\d{2,4}(?=\.)", text):
                    score -= 1
                return (-score, candidate["source_page"], candidate["image_url"])
            review_candidates = sorted(self.interior_image_candidates, key=image_rank)[:6]
            rows, receipt = reviewer(review_candidates, self.check)
            self.receipts.append(receipt)
        except SourceError as error:
            if isinstance(error, ProviderFailure):
                self.receipts.append(error.receipt)
            self.attempts.append({"kind": "interior_image_review", "status": "unavailable"})
            self.cutoff.append("Public interior images could not be visually reviewed")
            return
        approved = []
        review_ids = {item["image_url"] for item in review_candidates}
        for candidate, row in zip(review_candidates, rows):
            if not isinstance(row, dict):
                continue
            visible_interior = row.get("interior") is True and row.get("people_visible") is False
            distinctive = row.get("distinctive") is True
            item = {**candidate, "status": "approved" if visible_interior and distinctive else "not_distinctive_interior"}
            self.attempts.append({"kind": "interior_image_candidate", "status": item["status"],
                                  "source_page": candidate["source_page"]})
            if visible_interior and distinctive:
                theme = " ".join(str(row.get(key, "")).strip()[:100]
                                  for key in ("theme", "colors", "ambience") if row.get(key))
                if theme:
                    item["direction"] = theme[:260]
                    approved.append(item)
            else:
                item.pop("image_url", None)
            candidate.update(item)
        if approved:
            self.interior_image_direction = approved[0]["direction"]
        self.attempts.append({"kind": "interior_image_review", "status": "completed",
                "candidate_count": len(review_candidates),
                              "approved_count": len(approved)})

    def _extract(self, text, response, target, provider, allow_uncertain, target_anchored=False, focus=None):
        if not text.strip():
            self.cutoff.append(f"No visible content at {response.url}")
            return
        pending = deque(slices(text))
        while pending:
            chunk = pending.popleft()
            self.check()
            if self.chunk_count >= self.max_chunks:
                raise BudgetExceeded("Extraction budget reached; some retrieved content was not analyzed")
            self.chunk_count += 1
            try:
                if focus and hasattr(self.extractor, "extract_focused"):
                    extraction_target = dict(target)
                    if target_anchored:
                        extraction_target["_verified_source_branch_anchor"] = True
                    facts, receipt = self.extractor.extract_focused(extraction_target, chunk, focus, self.check)
                else:
                    extraction_target = dict(target)
                    if target_anchored:
                        extraction_target["_verified_source_branch_anchor"] = True
                    facts, receipt = self.extractor.extract(extraction_target, chunk, self.check)
                self.receipts.append(receipt)
                if focus:
                    self.attempts.append({"url": response.url, "kind": "targeted_extraction",
                                          "status": "extracted", "missing_key": focus,
                                          "cached": bool(receipt.get("cached"))})
            except SourceError as error:
                if isinstance(error, ProviderFailure):
                    self.receipts.append(error.receipt)
                self.cutoff.append(str(error))
                continue
            if facts is None:
                if len(chunk) > 2500:
                    midpoint = len(chunk) // 2
                    pending.extendleft([chunk[midpoint - 300:], chunk[:midpoint + 300]])
                else:
                    self.cutoff.append("Extraction provider returned incomplete structured output")
                continue
            rejected, accepted = 0, 0
            rejection_reasons = Counter()
            for fact in facts:
                rejection = grounding_rejection(fact, chunk, allow_uncertain, target_anchored)
                if rejection is None:
                    self.facts.add(fact, source("researched", response.url, response.observed_at, fact.quote, provider=provider))
                    accepted += 1
                else:
                    rejected += 1
                    rejection_reasons[f"{rejection}:{fact.area}.{fact.field}"] += 1
            self.attempts.append({"url": response.url, "kind": "extraction",
                                  "status": "accepted" if accepted else "no_facts",
                                  "accepted_facts": accepted, "focus": focus})
            if rejected:
                self.attempts.append({"url": response.url, "kind": "extraction", "status": "unverified",
                                      "rejected_facts": rejected,
                                      "rejection_reasons": dict(rejection_reasons)})
                self.cutoff.append("Some extracted facts lacked adequate source or location evidence")

    def _targeted_gaps(self):
        facts = self.facts.result()
        def found(area, field):
            return any(row["area"] == area and row["field"] == field and row["status"] != "conflict" for row in facts)
        missing = []
        service_names = {folded(row["entity"]) for row in facts
                         if row["area"] == "services" and row["field"] == "name" and row["status"] != "conflict"}
        priced_services = {folded(row["entity"]) for row in facts
                           if row["area"] == "services" and row["field"] == "price" and row["status"] != "conflict"}
        if not service_names:
            missing.append("services.name")
        if not found("services", "price") or (service_names and not service_names.issubset(priced_services)):
            missing.append("services.price")
        missing_policies = [field for field in ("cancellation", "deposit", "no_show", "lateness",
                                                 "emergency", "repeat_cancellation")
                            if not found("policies", field)]
        if missing_policies:
            missing.append("policies:" + ",".join(missing_policies))
        if not found("operations", "weekly_hours"):
            missing.append("operations.weekly_hours")
        roster = [dict(id=i, full_name=row["selected"]) for i, row in enumerate(facts)
                  if row["area"] == "staff" and row["field"] == "name" and row["selected"]]
        if not roster:
            missing.append("staff.name")
        elif len(match_photos(roster, self.staff_photos)[0]) < len(roster):
            missing.append("staff.photos")
        return missing

    def finish(self, target, candidates, status):
        facts = self.facts.result()
        for record in facts:
            if record["status"] == "conflict":
                self.questions.append({"kind": "conflict", "area": record["area"], "entity": record["entity"],
                                       "variant": record["variant"], "field": record["field"], "options": record["options"],
                                       "message": "Which published or supplied value is correct?"})
        missing = []
        for area, field in [("identity", "phone"), ("identity", "email"), ("identity", "timezone"),
                            ("operations", "weekly_hours"), ("services", "name"), ("services", "price"),
                            ("staff", "name"), ("policies", "cancellation"), ("policies", "deposit"),
                            ("policies", "no_show"), ("policies", "lateness")]:
            if not any(r["area"] == area and r["field"] == field and r["status"] != "conflict" for r in facts):
                missing.append(f"{area}.{field}")
        service_keys = {(folded(r["entity"]), folded(r["variant"])): (r["entity"], r["variant"])
                        for r in facts if r["area"] == "services" and r["field"] in {"name", "price", "duration"}}
        priced = {(folded(r["entity"]), folded(r["variant"])) for r in facts
                  if r["area"] == "services" and r["field"] == "price"}
        # The unqualified service name is covered by explicit price variants.
        prices_missing = sorted([{"service": display[0], "variant": display[1]} for (name, variant), display in service_keys.items()
                                 if (name, variant) not in priced and (variant or not any(p[0] == name for p in priced))],
                                key=lambda item: (item["service"], item["variant"]))
        if missing and status != "needs_identity":
            self.questions.append({"kind": "missing", "fields": missing,
                                   "message": "Can you provide the important details missing from public sources?"})
        if prices_missing and status != "needs_identity":
            self.questions.append({"kind": "missing_prices", "services": prices_missing,
                                   "message": "Do you have published or confirmed prices for these services?"})
        usage = {"maps_runs": 0, "maps_cost_usd": 0.0, "maps_cost_unknown": 0, "extraction_requests": 0,
                 "extraction_usage_unknown": 0, "input_tokens": 0, "output_tokens": 0, "cache_hits": 0}
        for receipt in self.receipts:
            if receipt.get("cached"):
                usage["cache_hits"] += 1
                continue
            if receipt["provider"] == "apify":
                usage["maps_runs"] += 1
                if isinstance(receipt.get("usage_usd"), (int, float)):
                    usage["maps_cost_usd"] += receipt["usage_usd"]
                else:
                    usage["maps_cost_unknown"] += 1
            elif receipt["provider"] in {"openrouter", "openai"}:
                usage["extraction_requests"] += 1
                if not receipt.get("usage"):
                    usage["extraction_usage_unknown"] += 1
                tokens = receipt.get("usage") or {}
                usage["input_tokens"] += tokens.get("input_tokens") or 0
                usage["output_tokens"] += tokens.get("output_tokens") or 0
        return {"schema_version": 1, "status": "partial" if status == "researched" and (self.cutoff or missing or self.questions) else status,
                "target": target, "candidates": candidates, "facts": facts, "questions": self.questions,
                "missing": missing, "coverage": {"attempts": self.attempts, "limitations": list(dict.fromkeys(self.cutoff)),
                "booking_links": self.booking_links, "unvisited_urls": self.unvisited, "website_requests": self.web.requests,
                "extraction_chunks": self.chunk_count, "elapsed_seconds": round(time.monotonic() - self.start, 2),
                "staff_photos": self.staff_photos,
                "interior_image_candidates": self.interior_image_candidates,
                "interior_image_direction": self.interior_image_direction},
                "provider_receipts": self.receipts, "provider_usage": usage}


def research_demo(store, generation, target, *, workspace=None, build_engine=ResearchEngine):
    """Service-side entry point for the future preparation worker, after atomic claim."""
    def guard():
        claimed_demo(store, generation, workspace=workspace)
    guard()
    result = build_engine(guard=guard).research(target)
    guard()
    return result
