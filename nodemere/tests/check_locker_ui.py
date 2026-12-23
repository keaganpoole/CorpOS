"""Local Vite browser exercise using only synthetic state; no real account."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

URL="http://127.0.0.1:5173/tests/locker-fixture.html"
OUT=Path(os.environ.get("LOCKER_TEST_OUTPUT", "artifacts/locker-ui"))


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        chrome=os.environ.get("LOCKER_TEST_CHROME")
        browser=pw.chromium.launch(headless=True,**({"executable_path":chrome} if chrome else {}))
        for width,height in ((1280,900),(390,844)):
            page=browser.new_page(viewport={"width":width,"height":height})
            # No external network from this synthetic fixture.
            page.route("**/*",lambda route: route.continue_() if route.request.url.startswith("http://127.0.0.1:5173/") else route.abort())
            page.goto(URL)
            page.get_by_text("Unsaved Changes",exact=True).wait_for()
            assert page.get_by_role("link",name="View report").count()==2
            assert page.get_by_role("button",name="Mark presented").is_disabled()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),"Horizontal overflow"
            page.screenshot(path=str(OUT/f"locker-{width}.png"),full_page=True)
            page.get_by_role("button",name="Reveal import code").first.click()
            page.get_by_text("00123456",exact=True).wait_for()
            page.get_by_role("button",name="Hide import code").click()
            assert page.get_by_text("00123456",exact=True).count()==0
            page.get_by_role("button",name="Reset Demo").click()
            page.get_by_role("button",name="Save & Reset").wait_for()
            page.get_by_role("button",name="Save & Reset").click()
            page.get_by_text("Ready for Preparation",exact=True).wait_for()
            page.get_by_role("button",name="Restore",exact=True).first.click()
            page.get_by_role("button",name="Confirm restore").click()
            page.get_by_text("Active demo",exact=True).wait_for()
            other=page.locator("article").filter(has_text="Pat's Salon")
            other.get_by_role("button",name="Delete Demo").click()
            other.get_by_text("Shared assets will be retained.",exact=False).wait_for()
            other.get_by_role("button",name="Delete Demo").click()
            assert other.count()==0
            active=page.locator("article").filter(has_text="Judy's Salon")
            active.get_by_role("button",name="Delete Demo").click()
            active.get_by_text("including unsaved changes",exact=False).wait_for()
            active.get_by_role("button",name="Delete Demo").click()
            page.get_by_text("Ready for Preparation",exact=True).wait_for()
            actions=page.evaluate("window.fixtureActions.map(a=>a.action)")
            assert actions==["reveal","save_reset","restore","delete_preview","delete","delete_preview","delete"],actions
            page.close()
        page=browser.new_page()
        page.goto(URL+"?role=viewer")
        page.get_by_text("Saved businesses",exact=True).wait_for()
        assert page.get_by_role("button",name="Reveal import code").count()==0
        assert page.get_by_role("button",name="Reset Demo").count()==0
        assert page.get_by_role("button",name="Delete Demo").count()==0
        browser.close()
    print("PASS: desktop and mobile Locker rendering, concealed code, save/reset, restore, confirmed delete, viewer restrictions")


if __name__=="__main__":
    main()
