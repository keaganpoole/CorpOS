from types import SimpleNamespace
from unittest.mock import MagicMock
from io import BytesIO

import pytest
from PIL import Image

from backend import demo_staff_photos as photos
from backend.demo_research_web import PageResponse, PublicWeb, SourceError


def page(html, path="team"):
    return PageResponse("https://salon.example/" + path, html, "today", "text/html")


def test_cards_lazy_profile_and_shared_photos():
    evidence = list(photos.candidates(page("""
        <article><h3>Ana</h3><img src="blank.png" data-src="/ana.jpg"></article>
        <article><img src="/same.jpg"><h3>Eva</h3></article>
        <article><h3>Jo</h3><img src="/same.jpg"></article>
        <article><h3>Sam</h3><img src="one.jpg"><img src="two.jpg"></article>
        <section><h3>Al</h3><h3>Lee</h3><img src="group.jpg"></section>
        <div><h3>Pat</h3><img src="https://other.example/pat.jpg"></div>
    """)))
    evidence.extend(photos.candidates(page(
        '<article><h1>Jane Doe</h1><img src="jane.jpg" alt="Jane Doe"></article>', "jane")))
    staff = [dict(id=name, full_name=name) for name in ("ANA", "Eva", "Jo", "Sam", "Al", "Lee", "Pat", "Jane Doe")]
    report = {"coverage": {"staff_photos": evidence}}
    catalog = {"profile": {"website": "https://salon.example"}, "staff": staff}
    review = photos.review_photos(report, catalog)
    assert review["matches"]["ANA"]["image_url"] == "https://salon.example/ana.jpg"
    assert review["matches"]["Jane Doe"]["source_page"].endswith("/jane")
    assert review["ambiguous"] == 4 and review["missing"] == 2
    staff.append(dict(id="duplicate", full_name="Ana"))
    staff[-2]["avatar"] = "existing"
    assert not photos.review_photos(report, catalog)["matches"]


def test_team_card_with_separate_job_heading_and_lazy_portrait():
    evidence = list(photos.candidates(page("""
        <article class="crew-card">
          <h2>River Jones</h2><h3>Project Manager</h3>
          <img alt="River Jones" src="data:image/gif;base64,AA" data-srcset="/river.jpg 1x, /river-2x.jpg 2x">
          <img alt="Company logo" src="/logo.png">
        </article>
    """, "crew")))
    assert len(evidence) == 1 and evidence[0]["image_url"] == "https://salon.example/river.jpg"
    report = {"coverage": {"staff_photos": evidence}}
    catalog = {"profile": {"website": "https://salon.example"}, "staff": [dict(id="1", full_name="River Jones")]}
    result = photos.review_photos(report, catalog)
    assert result["usable_urls"] == result["roster_name_matches"] == result["matched"] == 1


def test_download_redirect_and_invalid_raster():
    evidence = dict(source_page="https://salon.example/team", image_url="https://salon.example/ana.png")
    web = PublicWeb(lambda url: (302, {"location": "https://other.example/a.png"}, ""))
    web.policy = lambda url: (0, [])
    with pytest.raises(SourceError):
        photos.download(web, evidence)
    web.request = lambda url: (200, {"content-type": "image/png"}, b"bad")
    with pytest.raises(OSError):
        photos.download(web, evidence)


def test_preview_to_demonstration_upload(monkeypatch):
    row = dict(id="a", full_name="Ana")
    report = {"coverage": {"staff_photos": list(photos.candidates(page(
        '<article><h2>Ana</h2><img src="ana.jpg"></article>')))}}
    catalog = {"profile": {"website": "https://salon.example"}, "staff": [row]}
    catalog["staff_photos"] = photos.review_photos(report, catalog)
    tenant = SimpleNamespace(is_demo=True, business_id=22, owner_id="owner", demo_generation=3)
    db = MagicMock()
    db.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value.data = {
        "is_demo": True, "demo_generation": 3, "demo_state": "active"}
    query = db.table.return_value.select.return_value.eq.return_value.eq.return_value.single.return_value
    query.execute.return_value.data = dict(row, avatar="edited")
    content = BytesIO()
    Image.new("RGB", (50, 50)).save(content, "PNG")
    monkeypatch.setattr(photos, "download", lambda web, photo: content.getvalue())
    assert photos.apply_photos(db, tenant, catalog)["failed"] == 1
    db.storage.from_.assert_not_called()
    query.execute.side_effect = [SimpleNamespace(data=dict(row, avatar=None)), SimpleNamespace(data={"avatar": "url"})]
    bucket = db.storage.from_.return_value
    bucket.download.return_value = content.getvalue()
    bucket.get_public_url.return_value = "url"
    assert photos.apply_photos(db, tenant, catalog)["uploaded"] == 1
    db.table.return_value.update.assert_called_once_with({"avatar": "url"})
    db.storage.from_.assert_called_once_with("staff-avatars")
    tenant.is_demo = False
    with pytest.raises(ValueError):
        photos.apply_photos(db, tenant, catalog)

def test_research_collects_branch_bound_staff_images_independently():
    from backend.test_demo_research import fixture, TARGET, Maps, Extractor, ResearchEngine, ResearchCache, SITE
    pages, calls, web = fixture()
    pages[SITE + "/team"] = '<article><h2>Jane Doe</h2><img data-lazy-src="/jane.png"></article>'
    engine = ResearchEngine(maps=Maps(), extractor=Extractor(), web=web, cache=ResearchCache())
    report = engine.research(TARGET.model_copy(update={"single_location_confirmed": True}))
    coverage = report["coverage"]
    assert coverage["staff_photos"][0]["image_url"] == SITE + "/jane.png"
    assert coverage["staff_photos"][0]["source_page"] == SITE + "/team"
    assert SITE + "/jane.png" not in calls
    assert "interior_image_candidates" in coverage
    assert "interior_image_direction" in coverage
