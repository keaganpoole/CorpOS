"""Actual Settings preference component, isolated from customer data."""
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True, channel="chrome")
    for width in (1366,390):
        page = browser.new_page(viewport={"width":width,"height":850})
        page.route("**/*",lambda route: route.continue_() if "127.0.0.1:5173" in route.request.url else route.abort())
        page.goto("http://127.0.0.1:5173/tests/caller_auth_preferences.browser.html")
        booking=page.get_by_role("button",name="Verify New Bookings")
        registration=page.get_by_role("button",name="Verify New Customer Registration")
        booking.wait_for(timeout=30000)
        assert booking.get_attribute("aria-pressed")=="false"
        assert registration.get_attribute("aria-pressed")=="false"
        booking.click(); assert booking.get_attribute("aria-pressed")=="true"
        assert registration.get_attribute("aria-pressed")=="false"
        registration.click(); assert registration.get_attribute("aria-pressed")=="true"
        assert page.evaluate("window.savedCalls")=={"verify_new_bookings":True,"verify_new_registrations":True,"unrelated":True}
        booking.click(); assert booking.get_attribute("aria-pressed")=="false"
        assert registration.get_attribute("aria-pressed")=="true"
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=f"artifacts/caller-auth-preferences-{width}.png",full_page=True)
        page.close(); print(f"{width}px: independent toggles and layout PASS")
    browser.close()
