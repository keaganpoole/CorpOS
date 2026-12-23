"""Test the real native import panel on the Vite checkout, with synthetic responses."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

URL="http://127.0.0.1:5173/tests/demo-import-fixture.html"
OUT=Path(os.environ.get("DEMO_IMPORT_OUTPUT","artifacts/demo-import-ui"))


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        chrome=os.environ.get("LOCKER_TEST_CHROME")
        browser=pw.chromium.launch(headless=True,**({"executable_path":chrome} if chrome else {}))
        for width,height in ((1280,900),(390,844)):
            page=browser.new_page(viewport={"width":width,"height":height})
            page.route("**/*",lambda route: route.continue_() if route.request.url.startswith("http://127.0.0.1:5173/") else route.abort())
            page.goto(URL)
            page.get_by_role("button",name="Import from Demo").click()
            page.get_by_label("Demo ID").fill("87654321-4321-4321-4321-210987654321")
            page.get_by_label("Eight-digit code").fill("11111111")
            page.get_by_role("button",name="Review import").click()
            page.get_by_role("alert").wait_for()
            page.get_by_label("Eight-digit code").fill("00001234")
            page.screenshot(path=str(OUT/f"credentials-{width}.png"))
            page.get_by_role("button",name="Review import").click()
            panel=page.get_by_role("complementary",name="Demo import review")
            panel.get_by_text("Judy’s Salon").wait_for()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            group=panel.get_by_role("group",name="Choice for about us about_us")
            group.get_by_role("button",name="Append").click()
            price=panel.get_by_role("group",name="Choice for Haircut price")
            price.get_by_role("button",name="Overwrite").click()
            panel.get_by_role("button",name="Minimize import review").click()
            page.get_by_role("link",name="Edit business").click()
            page.get_by_role("button",name="Save edited bio").click()
            panel.get_by_role("button",name="Expand import review").click()
            panel.get_by_role("button",name="Recheck").click()
            panel.get_by_text("Updated bio from Settings").wait_for()
            assert group.get_by_role("button",name="Keep existing").get_attribute("aria-pressed")=="true"
            assert price.get_by_role("button",name="Overwrite").get_attribute("aria-pressed")=="true"
            assert price.get_by_role("button",name="Keep existing").evaluate("el=>getComputedStyle(el).backgroundColor") != price.get_by_role("button",name="Overwrite").evaluate("el=>getComputedStyle(el).backgroundColor")
            panel.screenshot(path=str(OUT/f"review-{width}.png"))
            assert not page.evaluate("Boolean(window.lastApply)")
            panel.get_by_role("button",name="Import all eligible").click()
            assert not page.evaluate("Boolean(window.lastApply)")
            panel.get_by_role("button",name="Confirm import").click()
            panel.get_by_text("Import complete").wait_for()
            assert page.evaluate("window.lastApply.choices") == {"price":"overwrite"}
            panel.screenshot(path=str(OUT/f"summary-{width}.png"))
            panel.get_by_role("button",name="Done").click()
            page.get_by_role("link",name="Settings").click()
            page.get_by_role("button",name="Import from Demo").click()
            page.get_by_label("Demo ID").fill("87654321-4321-4321-4321-210987654321")
            page.get_by_label("Eight-digit code").fill("00001234")
            page.get_by_role("button",name="Review import").click()
            panel.get_by_text("Judy’s Salon").wait_for()
            panel.get_by_role("button",name="Cancel import review").click()
            panel.wait_for(state="detached")
            assert page.evaluate("window.didCancel")
            page.close()
        browser.close()
    print("PASS: desktop and mobile credentials, persistent navigation, minimize, recheck, conflict preservation, confirmation and cancellation")


if __name__=="__main__":
    main()
