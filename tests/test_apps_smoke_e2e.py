"""Playwright smoke across the feature apps, with seeded fixture data and an owner login.

Each home page and one key flow must return 200, show a heading, log no server error, and
raise no browser console error. Screenshots go to artifacts/smoke/ (override with
SMOKE_ARTIFACTS). No live network: the server is the SQLite `live_server` fixture, World Data
browser fetch is off, and the browser aborts any non-local request.

Skipped when Playwright or a headless browser is missing, same as tests/test_smoke_e2e.py.
`make smoke` runs this file together with that one (`pytest -m e2e`).

Meals is on a parallel branch, so it is not in this suite. Add it later with one line in
SMOKE_HOMES: ("meals-home", "/meals/", "Meal Planner", "[data-app-home='meals']")
"""
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e
pytest.importorskip("playwright.sync_api")

# (screenshot name, path, heading substring, selector that must be visible)
# Meals, when that app has merged: ("meals-home", "/meals/", "Meal Planner", "[data-app-home='meals']")
SMOKE_HOMES = (
    ("worlddata-home", "/worlddata/", "World Data", "[data-app-home='worlddata']"),
    ("commodities-home", "/commodities/", "Commodities Tracker", "[data-row='commodity']"),
    ("portfolio-home", "/portfolio/", "Macro Portfolio Planner", "[data-row='holding']"),
    ("realestate-home", "/realestate/", "Real Estate Watch", "[data-row='watch-area']"),
    ("projects-home", "/projects/", "Project Builder", "[data-app-home='projects']"),
    ("ashtanga-home", "/ashtanga/", "practice companion", "[data-series='primary']"),
    ("ashtanga-library", "/ashtanga/poses", "Asana Library", "[data-ash-results] [data-pose]"),
    ("ashtanga-section", "/ashtanga/series/primary/sun-a", "Sun Salutation A", "[data-ash-flow] [data-step='1']"),
)


def _artifact_dir() -> Path:
    raw = os.environ.get("SMOKE_ARTIFACTS", "artifacts/smoke")
    path = Path(raw)
    if not path.is_absolute():
        path = Path(__file__).resolve().parents[1] / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def _shot(page, name):
    page.screenshot(path=str(_artifact_dir() / f"{name}.png"), full_page=True)


def _quiet(live_server, page, marks, where):
    logs = live_server.server_errors[marks[0]:]
    console = page.console_errors[marks[1]:]
    external = page.external_urls[marks[2]:]
    assert not logs, f"{where} server error log:\n" + "\n".join(logs)
    assert not console, f"{where} browser console errors:\n" + "\n".join(console)
    assert not external, f"{where} blocked live network:\n" + "\n".join(external)


def _marks(live_server, page):
    return (len(live_server.server_errors), len(page.console_errors), len(page.external_urls))


def _wait_charts(page):
    page.wait_for_function(
        """() => [...document.querySelectorAll('.chart-status')].every(
            (el) => !el.textContent.includes('Loading'))""",
        timeout=10000,
    )
    stuck = page.locator(".chart-status", has_text="unavailable")
    assert stuck.count() == 0, stuck.all_inner_texts()


def _open(live_server, page, path, heading, name, extra):
    """GET path, require 200 plus a visible heading, then save a screenshot."""
    marks = _marks(live_server, page)
    resp = page.goto(live_server + path, wait_until="load", timeout=20000)
    page.locator("h1").first.wait_for(state="visible", timeout=10000)
    _wait_charts(page)
    _shot(page, name)
    assert resp is not None and resp.status == 200, f"{path} status {getattr(resp, 'status', None)}"
    text = page.locator("h1").first.inner_text()
    assert heading in text, text
    page.locator(extra).first.wait_for(state="visible", timeout=10000)
    assert path.split("?", 1)[0].split("#", 1)[0] in page.url
    _quiet(live_server, page, marks, path)


def _href(page, selector):
    link = page.locator(selector).first
    link.wait_for(state="visible", timeout=10000)
    href = link.get_attribute("href")
    assert href, selector
    return href


def _login(live_server, page):
    marks = _marks(live_server, page)
    page.goto(live_server + "/login", wait_until="load")
    page.fill("#email", "owner@e2e.local")
    page.fill("#password", "password123")
    page.click("button:has-text('Sign in')")
    page.wait_for_url("**/dashboard")
    assert "owner" in page.content()
    _quiet(live_server, page, marks, "/login")


def test_seeded_app_homes_and_key_flows(live_server, page):
    """Homes for the five apps, then one key flow each. Meals is not included."""
    assert all("/meals" not in path for _, path, _, _ in SMOKE_HOMES)
    _login(live_server, page)
    links = {}
    for name, path, heading, extra in SMOKE_HOMES:
        _open(live_server, page, path, heading, name, extra)
        if name == "commodities-home":
            links["crude"] = _href(page, "[data-row='commodity'] a:has-text('Example Crude Oil (fake)')")
        elif name == "portfolio-home":
            page.locator("#returns").wait_for(state="visible")
            assert page.locator("[data-row='return']").count() >= 1
            page.locator("#returns").screenshot(path=str(_artifact_dir() / "portfolio-returns.png"))
        elif name == "realestate-home":
            assert page.locator("[data-row='watch-area']", has_text="Example 3 hour ring").count() >= 1
            links["property"] = _href(
                page, "[data-row='property'] a:has-text('Example Oak Hollow parcel (fake)')")
        elif name == "worlddata-home":
            links["thesis"] = _href(page, "[data-row='thesis'][data-domain='oil_energy'] a")
        elif name == "projects-home":
            links["project"] = _href(
                page, "[data-row='project-progress'] a:has-text('Example Garden Shed (fake)')")

    _open(live_server, page, links["crude"], "Example Crude Oil", "commodities-detail",
          "[data-commodity-detail]")
    _open(live_server, page, links["thesis"], "Oil more scarce", "worlddata-series",
          "[data-detail-series-links]")
    assert page.locator("[data-row='series-link']").count() >= 1
    _open(live_server, page, links["property"], "Example Oak Hollow", "realestate-property",
          "[data-property-detail]")
    _open(live_server, page, links["project"], "Example Garden Shed", "projects-detail",
          "[data-row='task']")
    assert page.locator("[data-row='task']").count() >= 1
