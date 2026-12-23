"""Browser exercise of the Vite components at localhost:5173 with synthetic API responses."""
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

BASE = "http://localhost:5173"
USER = "33333333-3333-4333-8333-333333333333"
REQUEST = {"id": "12345678-abcd-4321-9838-123456789012", "outcome": "pending",
           "requested_by": USER, "requested_at": "2026-12-22T14:00:00Z"}


def run(browser, width):
    page = browser.new_page(viewport={"width": width, "height": 900})
    errors, actions = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    status = {"role": "owner", "viewers": [], "history": [REQUEST],
              "business": {"name": "Judy’s Salon", "demo_generation": 7, "demo_state": "active"}}

    def intercept(route):
        request = route.request
        url = urlsplit(request.url)
        path = url.path
        if url.netloc != "localhost:5173":
            return route.abort()
        if path == "/src/App.jsx":
            # Keep Vite's real React instance, components, API client and styles.
            source = route.fetch().text()
            react = re.search(r'"/node_modules/\.vite/deps/react\.js[^"]*"', source)[0]
            router = re.search(r'"/node_modules/\.vite/deps/react-router-dom\.js[^"]*"', source)[0]
            controls = re.search(r'"/src/sonar/components/DemoControl\.jsx[^"]*"', source)[0]
            return route.fulfill(content_type="application/javascript", body=f"""
              import React from {react};
              import {{BrowserRouter}} from {router};
              import {{Locker,DemoProvider,DemoNotification}} from {controls};
              import Account from '/src/sonar/components/AccountLifecycleSection.jsx';
              import '/src/sonar/dashboard-responsive.css';
              import '/src/sonar/dashboard-phone.css';
              const h = React.createElement;
              export default function App() {{
                return h(BrowserRouter,null,location.pathname === '/locker' ? h(Locker) :
                  h(DemoProvider,null,h(DemoNotification),h(Account)));
              }}
            """)
        if path == "/src/contexts/AuthContext.jsx":
            return route.fulfill(content_type="application/javascript", body="export const useAuth=()=>({});")
        if path == "/src/sonar/lib/supabase.js":
            return route.fulfill(content_type="application/javascript", body="""
                export const supabase={auth:{getSession:async()=>({data:{session:{access_token:'offline'}}})}};
            """)
        if path.startswith("/api/"):
            assert request.headers.get("authorization") == "Bearer offline"
            if path == "/api/demo/status":
                if url.query and status["role"] not in ("owner", "viewer"):
                    return route.fulfill(status=403, json={"detail": "Locked"})
                return route.fulfill(json=status)
            if path == "/api/demo/control":
                payload = request.post_data_json
                actions.append(payload)
                action = payload["action"]
                if action in ("grant", "revoke"):
                    status["viewers"] = [USER] if action == "grant" else []
                elif action == "request":
                    status["history"] = [REQUEST]
                else:
                    status["history"] = [dict(REQUEST, outcome="denied" if action == "deny" else "completed")]
                    if action != "deny":
                        status["business"].update(demo_generation=8, demo_state="ready")
                return route.fulfill(json={"outcome": action})
            return route.abort()
        return route.continue_()

    page.route("**/*", intercept)
    def visit(path="/locker"):
        page.goto(BASE + path)
        assert not errors, errors

    def button(name):
        return page.get_by_role("button", name=name, exact=True)
    def screenshot(name):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if os.getenv("DEMO_UI_PROOF"):
            page.screenshot(path=str(Path(os.environ["DEMO_UI_PROOF"]) / f"demo-{name}-{width}.png"), full_page=True)

    visit()
    expect(button("Approve")).to_be_visible()
    screenshot("locker")
    button("Approve").click()
    expect(button("Confirm reset")).to_be_visible()
    assert not actions
    button("Cancel").click()
    button("Deny").click()
    expect(button("Reset Demo")).to_be_visible()
    assert actions[-1] == {"action": "deny", "generation": 7, "ticket": REQUEST["id"]}
    button("Reset Demo").click()
    button("Confirm reset").click()
    expect(page.get_by_text("Ready for Preparation")).to_be_visible()
    assert actions[-1] == {"action": "reset", "generation": 7}
    page.get_by_label("Viewer account ID").fill(USER)
    button("Add viewer").click()
    expect(button("Revoke")).to_be_visible()
    button("Revoke").click()
    expect(button("Revoke")).to_have_count(0)
    status["role"] = "rep"
    visit("/dashboard")
    try:
        expect(button("Request Demo Reset")).to_be_visible(timeout=10000)
    except AssertionError:
        print(page.locator("body").inner_text()[:350], errors, status, actions)
        raise
    expect(button("Reset workspace")).to_have_count(0)
    screenshot("settings")
    button("Request Demo Reset").click()
    expect(button("Request pending")).to_be_disabled()
    visit()
    expect(page.get_by_text("Locker access required.")).to_be_visible()
    expect(button("Approve")).to_have_count(0)
    status["role"] = "viewer"
    visit()
    expect(page.get_by_text("Judy’s Salon")).to_be_visible()
    expect(button("Approve")).to_have_count(0)
    status["role"] = "owner"
    visit("/dashboard")
    expect(page.get_by_text("Open Locker →")).to_be_visible()
    visit()
    button("Approve").click()
    button("Confirm reset").click()
    expect(button("Reset Demo")).to_be_visible()
    assert actions[-1] == {"action": "approve", "generation": 8, "ticket": REQUEST["id"]}
    status.update(business=None, history=[])
    visit()
    expect(page.get_by_text("No demo account connected")).to_be_visible()
    expect(button("Reset Demo")).to_have_count(0)
    status["role"] = None
    visit("/dashboard")
    expect(button("Reset workspace")).to_be_visible()
    expect(button("Request Demo Reset")).to_have_count(0)
    assert not errors, errors
    page.close()
    print("PASS", width, "owner, rep, viewer, unassigned, ordinary, dashboard, reset actions")


if __name__ == "__main__":
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        for viewport in (1366, 390):
            run(browser, viewport)
        browser.close()
