"""Browser verification of the real service modals against the canonical Vite checkout."""
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True, channel="chrome")
    for view in ("settings", "onboarding"):
        page=browser.new_page(viewport={"width":1366,"height":850})
        page.route("**/*", lambda route: route.continue_() if "127.0.0.1:5173" in route.request.url else route.abort())
        page.goto(f"http://127.0.0.1:5173/tests/service_duration_modal.browser.html?view={view}")
        duration=page.get_by_role("spinbutton",name="Service duration in minutes")
        duration.wait_for(timeout=30000)
        page.get_by_placeholder("e.g., Haircut").count()
        page.locator("input[autofocus]").count()
        page.locator("input[type=text]").first.fill("Test Service")
        save=page.get_by_role("button",name="Save service")
        duration.fill("0")
        assert save.is_disabled()
        duration.fill("90")
        assert save.is_enabled()
        page.screenshot(path=f"artifacts/service-duration-{view}.png",full_page=True)
        save.click()
        assert page.evaluate("window.savedFixture.duration_minutes")=="90"
        page.goto(f"http://127.0.0.1:5173/tests/service_duration_modal.browser.html?view={view}&edit=1")
        duration.wait_for()
        assert duration.input_value()=="75"
        duration.fill("45")
        save.click()
        assert page.evaluate("window.savedFixture.duration_minutes")=="45"
        page.set_viewport_size({"width":390,"height":844})
        page.reload()
        duration.wait_for()
        assert duration.input_value()=="75"
        duration.scroll_into_view_if_needed()
        page.screenshot(path=f"artifacts/service-duration-{view}-mobile.png",full_page=True)
        assert save.is_enabled()
        page.close()
        print(view, "create/edit/validation/mobile PASS")
    browser.close()
