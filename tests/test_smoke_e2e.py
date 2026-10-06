"""Headless-browser smoke test: boots a real server and clicks through the app.

Uses Playwright. Locally it reuses system Chrome if present (CHROME_PATH or google-chrome);
in CI it uses `playwright install chromium`. Skipped automatically if neither is available.
"""
import os
import shutil
import threading

import pytest

pytestmark = pytest.mark.e2e
sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture()
def live_server(tmp_path):
    from werkzeug.serving import make_server

    from platform_app import create_app
    from platform_app.core.extensions import db
    from platform_app.apps.demo.models import Greeting
    from platform_app.core.models import User

    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'e2e.db'}",
                                 "CSRF_ENABLED": True})
    with app.app_context():
        db.create_all()
        from platform_app.core.workspaces import ensure_default_workspace, set_membership
        from platform_app.core.data.fake_seed import ensure_fake_series
        ws = ensure_default_workspace()
        ensure_fake_series(commit=False)
        db.session.add(Greeting(name="World", message="Hello, world!", workspace_id=ws.id))
        u = User(email="owner@e2e.local", name="Owner")
        u.set_password("password123")
        db.session.add(u)
        set_membership(u, ws, "owner")
        db.session.commit()
    server = make_server("127.0.0.1", 0, app, threaded=True)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture()
def page():
    exe = os.environ.get("CHROME_PATH") or shutil.which("google-chrome") or shutil.which("chromium")
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe \
                else p.chromium.launch()
        except Exception as e:  # pragma: no cover
            pytest.skip(f"no headless browser available: {e}")
        pg = browser.new_page()
        yield pg
        browser.close()


def test_home_add_greeting_login_admin_docs(live_server, page):
    page.goto(live_server + "/")
    assert page.locator("h1").inner_text() == "Hello, world!"
    page.fill("#name", "Playwright")
    page.fill("#message", "Smoke test loaf")
    page.click("text=Bake it into the database")
    page.wait_for_selector("text=Smoke test loaf")

    page.goto(live_server + "/login")
    page.fill("#email", "owner@e2e.local")
    page.fill("#password", "password123")
    page.click("button:has-text('Sign in')")
    page.wait_for_url("**/dashboard")
    assert "owner" in page.content()

    resp = page.goto(live_server + "/admin/")
    assert resp.status == 200 and "Owner-only control room" in page.content()
    resp = page.goto(live_server + "/docs")
    assert resp.status == 200
    page.wait_for_selector(".swagger-ui", timeout=15000)


def test_commodities_add_row_through_form(live_server, page):
    """P2.2: member+ can add a commodity via the HTMX/HTML form on the app page."""
    page.goto(live_server + "/login")
    page.fill("#email", "owner@e2e.local")
    page.fill("#password", "password123")
    page.click("button:has-text('Sign in')")
    page.wait_for_url("**/dashboard")

    page.goto(live_server + "/commodities/")
    page.wait_for_selector('[data-create-form="commodity"]')
    page.fill("#name", "E2E Copper")
    page.fill("#category", "metals")
    page.fill("#unit", "lb")
    page.click('[data-create-form="commodity"] button[type="submit"]')
    page.wait_for_selector('text=E2E Copper', timeout=10000)
    assert page.locator('[data-row="commodity"]').filter(has_text="E2E Copper").count() >= 1
