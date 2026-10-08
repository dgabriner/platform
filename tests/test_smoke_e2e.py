"""Headless-browser smoke test: boots a real server and clicks through the demo app.

Uses Playwright. Locally it reuses system Chrome if present (CHROME_PATH or google-chrome);
in CI it uses `playwright install chromium`. Skipped automatically if neither is available.
The live server and browser page fixtures live in tests/conftest.py (shared with the app suite).
"""
import pytest

pytestmark = pytest.mark.e2e
pytest.importorskip("playwright.sync_api")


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
