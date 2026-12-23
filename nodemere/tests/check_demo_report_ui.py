"""Desktop/mobile report browser and PDF export with mock providers and the real report model."""
import json
import os
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright

sys.path.insert(0,str(Path(__file__).parents[1]))
from backend.test_demo_reports import fixture_report
from backend.demo_reports import pdf_document

OUT=Path(os.environ.get("DEMO_REPORT_OUTPUT","artifacts/demo-report-ui"))
URL="http://127.0.0.1:5173/tests/demo-report-fixture.html"


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    doc=fixture_report()
    pdf=pdf_document(doc)
    (OUT/"preparation-report.pdf").write_bytes(pdf)
    (OUT/"long-preparation-report.pdf").write_bytes(pdf_document(fixture_report(True)))
    def routes(route):
        if route.request.url.endswith("/tests/report-model.json"):
            return route.fulfill(content_type="application/json",body=json.dumps(doc))
        if route.request.url.endswith("/tests/report-fixture.pdf"):
            return route.fulfill(content_type="application/pdf",body=pdf)
        if route.request.url.startswith("http://127.0.0.1:5173/"): return route.continue_()
        return route.abort()
    with sync_playwright() as pw:
        chrome=os.environ.get("LOCKER_TEST_CHROME")
        browser=pw.chromium.launch(headless=True,**({"executable_path":chrome} if chrome else {}))
        for width,height in ((1280,900),(390,844)):
            page=browser.new_page(viewport={"width":width,"height":height},accept_downloads=True)
            page.route("**/*",routes)
            page.goto(URL)
            page.get_by_role("heading",name=doc["name"],exact=True).wait_for()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            page.screenshot(path=str(OUT/f"report-{width}.png"))
            assert page.get_by_role("button",name="Approve version 1").is_disabled()
            page.get_by_role("textbox",name="Search report").fill("Haircut")
            page.get_by_role("heading",name="Haircut",exact=True).wait_for()
            assert page.get_by_role("heading",name="Business overview").count()==0
            page.get_by_role("textbox",name="Search report").fill("")
            page.get_by_role("button",name="Show 1 source",exact=True).first.click()
            assert page.get_by_role("link",name="https://judy.example").count()>0
            with page.expect_download() as downloaded:
                page.get_by_role("button",name="Download PDF").click()
            requested=downloaded.value
            requested.save_as(OUT/f"download-{width}.pdf")
            assert (OUT/f"download-{width}.pdf").read_bytes()==pdf
            for box in page.get_by_role("checkbox").all(): box.check()
            page.get_by_role("button",name="Approve version 1").click()
            page.get_by_text("Approved saved version",exact=True).wait_for()
            assert page.evaluate("window.lastReview.tested_demo") is True
            page.close()
        doc["role"]="viewer";doc["can_approve"]=False
        page=browser.new_page()
        page.route("**/*",routes)
        page.goto(URL)
        page.get_by_text("Awaiting human approval",exact=True).wait_for()
        assert page.get_by_role("checkbox").count()==0
        page.close()
        doc["role"]="rep";doc["can_approve"]=True
        page=browser.new_page()
        page.route("**/*",routes)
        page.goto(URL)
        page.get_by_role("button",name="Approve version 1").wait_for()
        assert page.get_by_role("checkbox").count()==3
        browser.close()
    print("PASS: desktop/mobile report, search, source links, matching PDF download, human approval, viewer access")


if __name__=="__main__":
    main()
