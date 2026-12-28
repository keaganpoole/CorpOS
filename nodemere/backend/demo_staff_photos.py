"""Public staff photos for reviewed sales demo rosters."""
from collections import Counter, defaultdict
from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

from bs4 import BeautifulSoup

from .demo_research_web import PublicWeb, SourceError, canonical, domain
from .upload_validation import normalize_avatar

MAX_CANDIDATES = 120
HEADINGS = "h1,h2,h3,h4,h5,h6"
TEAM = re.compile(r"team|staff|stylist|artist|our people|meet our|crew|leadership|employees", re.I)


def key(name):
    return " ".join(name.casefold().split())


def official(page, url):
    return urlsplit(url).scheme == "https" and domain(page) == domain(url)


def candidates(page):
    if urlsplit(page.url).scheme != "https":
        return
    doc = BeautifulSoup(page.body, "html.parser")
    team_page = TEAM.search(page.url + " " + (doc.title.get_text() if doc.title else ""))
    headings = doc.select(HEADINGS)
    if len(headings) > 500:
        return
    single_heading = len(doc.select("h1")) == 1
    for heading in headings:
        name = heading.get_text(" ", strip=True)
        name = re.split(r"\s+(?:level\s+\d+|creative director|salon manager|stylist)\b", name, flags=re.I)[0]
        if not re.fullmatch(r"[^\W\d_]+(?:[ .’'\-][^\W\d_]+){0,4}", name) or TEAM.search(name):
            continue
        profile = heading.name == "h1" and single_heading
        for card in heading.parents:
            if card.name in ("html", "body", "main"):
                break
            images = card.select("img")
            if not images:
                continue
            label = " ".join(card.get("class", []))
            # A profile may include a job-title heading, decorative icons or
            # multiple image sizes. An exact alt match is stronger than layout.
            exact = [img for img in images if key(img.get("alt", "")) == key(name)]
            if exact:
                images = exact
            elif len(card.select(HEADINGS)) != 1:
                break
            if not team_page and not TEAM.search(label) and not (profile and len(images) == 1
                    and key(images[0].get("alt", "")) == key(name)):
                break
            if re.search(r"photo coming soon|placeholder|no photo", card.get_text(" ", strip=True), re.I):
                break
            if images[0].get("alt") and key(images[0]["alt"]) != key(name):
                break
            urls = set()
            for image in images:
                src = next((image.get(attr) for attr in ("data-src", "data-lazy-src", "data-original", "src")
                            if image.get(attr) and not image[attr].startswith("data:")), "")
                if not src:
                    srcset = image.get("data-srcset") or image.get("srcset") or ""
                    src = srcset.split(",")[0].strip().split(" ")[0]
                if not src or src.startswith("data:"):
                    continue
                try:
                    url = canonical(urljoin(page.url, src))
                    if official(page.url, url):
                        urls.add(url)
                except SourceError:
                    continue
            yield dict(name=name, source_page=page.url, observed_at=page.observed_at,
                       image_url=next(iter(urls)) if len(urls) == 1 and (exact or len(images) == 1) else None)
            break


def match(staff, evidence):
    names = Counter(key(row["full_name"]) for row in staff)
    photos = defaultdict(dict)
    owners = defaultdict(set)
    for item in evidence:
        name, url = key(item["name"]), item["image_url"]
        photos[name][url] = item
        owners[url].add(name)
    result, counts = {}, Counter(matched=0, missing=0, ambiguous=0, existing=0)
    for row in staff:
        name = key(row["full_name"])
        choices = photos[name]
        if row.get("avatar"):
            counts["existing"] += 1
        elif not choices:
            counts["missing"] += 1
        elif (names[name] != 1 or len(choices) != 1 or None in choices
              or len(owners[next(iter(choices))]) != 1):
            counts["ambiguous"] += 1
        else:
            result[row["id"]] = next(iter(choices.values()))
            counts["matched"] += 1
    return result, dict(counts)


def download(web, photo):
    page = photo["source_page"]
    response = web.fetch(photo["image_url"], lambda url: official(page, url), image=True)
    return normalize_avatar(response.body)


def upload(db, tenant, row, content):
    if not tenant.is_demo or row.get("avatar"):
        raise ValueError("Expected empty demo avatar")
    current = (db.table("staff").select("id,full_name,avatar")
               .eq("business_id", tenant.business_id).eq("id", row["id"]).single().execute().data)
    if current["full_name"] != row["full_name"] or current["avatar"] != row.get("avatar"):
        raise ValueError("Staff changed before upload")
    bucket = db.storage.from_("staff-avatars")
    path = f"{tenant.owner_id}/{tenant.business_id}/avatar-{uuid4().hex}.png"
    bucket.upload(path, content, {"content-type": "image/png", "upsert": "false"})
    if bucket.download(path) != content:
        raise ValueError("Avatar verification failed")
    url = bucket.get_public_url(path)
    if not isinstance(url, str):
        url = url["publicUrl"]
    query = (db.table("staff").update({"avatar": url}).eq("business_id", tenant.business_id)
             .eq("id", row["id"]))
    query = query.is_("avatar", "null") if row.get("avatar") is None else query.eq("avatar", "")
    query.execute()
    saved = (db.table("staff").select("avatar").eq("business_id", tenant.business_id)
             .eq("id", row["id"]).single().execute().data)
    if saved["avatar"] != url:
        raise ValueError("Staff changed during upload")
    return url


def review_photos(report, catalog=None):
    evidence = report["coverage"].get("staff_photos", [])
    if catalog is None:
        return {"candidates": len(evidence), "sources": evidence[:12]}
    site = catalog["profile"].get("website")
    try:
        evidence = [item for item in evidence if site and domain(site) == domain(item["source_page"])]
    except SourceError:
        evidence = []
    selected, counts = match(catalog["staff"], evidence)
    staff_names = {key(row["full_name"]) for row in catalog["staff"]}
    return {**counts, "matches": selected, "candidates": len(evidence),
            "usable_urls": sum(bool(item.get("image_url")) for item in evidence),
            "roster_name_matches": len(staff_names & {key(item["name"]) for item in evidence})}


def apply_photos(db, tenant, catalog):
    """Run after the atomic demo load. An unavailable photo cannot fail the load."""
    matches = catalog.get("staff_photos", {}).get("matches", {})
    counts = dict(uploaded=0, failed=0, skipped=0)
    for field in ("matched", "missing", "ambiguous", "existing"):
        counts[field] = catalog.get("staff_photos", {}).get(field, 0)
    if not matches:
        return counts
    if not tenant.is_demo:
        raise ValueError("Demo required")
    web = PublicWeb()
    rows = {row["id"]: row for row in catalog["staff"]}
    validated = {}
    remaining_bytes = 64 * 1024 * 1024
    digests = Counter()
    for staff_id, photo in matches.items():
        try:
            row = rows[staff_id]
            if row.get("avatar") or key(row["full_name"]) != key(photo["name"]):
                counts["skipped"] += 1
                continue
            content = download(web, photo)
            if len(content) > remaining_bytes:
                counts["skipped"] += 1
                continue
            remaining_bytes -= len(content)
            digest = sha256(content).digest()
            digests[digest] += 1
            validated[staff_id] = (content, digest)
        except Exception:
            counts["failed"] += 1
    for staff_id, (content, digest) in validated.items():
        if digests[digest] > 1:
            counts["skipped"] += 1
            continue
        try:
            demo = (db.table("businesses").select("is_demo,demo_generation,demo_state")
                    .eq("id", tenant.business_id).single().execute().data)
            if (demo["is_demo"] is not True or demo["demo_generation"] != tenant.demo_generation
                    or demo["demo_state"] != "active"):
                counts["skipped"] += 1
                continue
            upload(db, tenant, rows[staff_id], content)
            counts["uploaded"] += 1
        except Exception:
            counts["failed"] += 1
    return counts
