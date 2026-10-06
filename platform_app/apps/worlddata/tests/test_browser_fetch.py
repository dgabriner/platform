"""Browser allowlist fetch (W1.6): fixtures offline; live off by default."""
import pytest

from platform_app.apps.worlddata.browser import (
    BROWSER_ALLOWLIST, DEMO_BROWSER_FIXTURES, FIXTURE_DIR, browser_live_fetch_enabled,
    fetch_browser_body, ingest_browser_page, is_allowlisted, parse_html_page,
)
from platform_app.apps.worlddata.models.feed import Feed
from platform_app.apps.worlddata.models.news_item import NewsItem
from platform_app.apps.worlddata.rss import ingest_feed, poll_due_feeds
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.testing import make_row

EIA_PAGE = "https://www.eia.gov/todayinenergy/"


def test_allowlist_and_fixture_exist():
    assert EIA_PAGE in BROWSER_ALLOWLIST
    assert is_allowlisted(EIA_PAGE)
    assert not is_allowlisted("https://evil.example/page")
    path = FIXTURE_DIR / DEMO_BROWSER_FIXTURES[EIA_PAGE]
    assert path.is_file()
    parsed = parse_html_page(path.read_text(), page_url=EIA_PAGE)
    assert "Today in Energy" in parsed["title"]
    assert parsed["url"] == EIA_PAGE
    assert parsed["summary"]


def test_live_flag_defaults_off(app):
    app.config.pop("WORLDDATA_BROWSER_LIVE_FETCH", None)
    assert browser_live_fetch_enabled() is False


def test_fetch_uses_fixture_when_live_off(app):
    app.config["WORLDDATA_BROWSER_LIVE_FETCH"] = False
    app.config["CONNECTOR_ALLOW_NETWORK"] = False
    body = fetch_browser_body(EIA_PAGE)
    assert b"Today in Energy" in body
    assert b"fixture" in body.lower()


def test_fetch_rejects_non_allowlisted(app):
    app.config["WORLDDATA_BROWSER_LIVE_FETCH"] = False
    with pytest.raises(PermissionError, match="allowlist"):
        fetch_browser_body("https://evil.example/x")


def test_ingest_browser_page_from_fixture(app, db):
    feed = make_row(Feed, name="EIA page", kind="browser_page", url=EIA_PAGE,
                    enabled=True, poll_minutes=60)
    body = (FIXTURE_DIR / DEMO_BROWSER_FIXTURES[EIA_PAGE]).read_bytes()
    out = ingest_browser_page(feed, body=body)
    assert out["added"] == 1 and out.get("kind") == "browser_page"
    assert ingest_browser_page(feed, body=body)["added"] == 0
    items = db.session.execute(
        db.select(NewsItem).where(NewsItem.feed_id == feed.id)).scalars().all()
    assert len(items) == 1 and items[0].url == EIA_PAGE


def test_ingest_feed_dispatches_browser_kind(app, db):
    feed = make_row(Feed, name="Via ingest_feed", kind="browser_page", url=EIA_PAGE,
                    enabled=True, poll_minutes=60)
    body = (FIXTURE_DIR / DEMO_BROWSER_FIXTURES[EIA_PAGE]).read_bytes()
    assert ingest_feed(feed, body=body)["added"] == 1


def test_poll_due_includes_browser_with_fake_transport(app, db):
    """When live is on, FakeTransport serves HTML without real network."""
    feed = make_row(Feed, name="Poll browser", kind="browser_page", url=EIA_PAGE,
                    enabled=True, poll_minutes=60)
    html = (FIXTURE_DIR / DEMO_BROWSER_FIXTURES[EIA_PAGE]).read_bytes()
    fake = FakeTransport()
    fake.add("/todayinenergy/", body=html, headers={"content-type": "text/html"})
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep
    app.config["WORLDDATA_BROWSER_LIVE_FETCH"] = True
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    out = poll_due_feeds()
    assert out["feeds"] >= 1 and out["errors"] == 0
    assert fake.calls
    assert db.session.execute(
        db.select(db.func.count(NewsItem.id)).where(NewsItem.feed_id == feed.id)).scalar() == 1


def test_seed_includes_browser_feed(app, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    feeds = db.session.execute(
        db.select(Feed).where(Feed.kind == "browser_page")).scalars().all()
    assert len(feeds) == 1 and feeds[0].url == EIA_PAGE
    n = db.session.execute(
        db.select(db.func.count(NewsItem.id)).where(NewsItem.feed_id == feeds[0].id)).scalar()
    assert n == 1


@pytest.mark.network
def test_live_browser_fetch_marked_network_only(app):
    """Opt-in live path: skipped unless WORLDDATA_BROWSER_LIVE_FETCH and real network allowed.

    Default CI never runs this against the public internet.
    """
    if not browser_live_fetch_enabled():
        pytest.skip("WORLDDATA_BROWSER_LIVE_FETCH not enabled")
    if not app.config.get("CONNECTOR_ALLOW_NETWORK"):
        pytest.skip("CONNECTOR_ALLOW_NETWORK is false")
    # Still require FakeTransport in this suite so STRICT never dials out even if marked.
    if app.extensions.get("connector_transport") is None:
        pytest.skip("no FakeTransport; refusing live network in automated suite")
