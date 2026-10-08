"""Feeds, RSS ingest from fixtures, poll job, API (W1.5)."""

from platform_app.apps.worlddata.models.feed import Feed
from platform_app.apps.worlddata.models.news_item import NewsItem
from platform_app.apps.worlddata.rss import (
    DEMO_FEED_FIXTURES, FIXTURE_DIR, fingerprint_for, ingest_feed, parse_rss, poll_due_feeds,
)
from platform_app.apps.worlddata.seed_data import DEMO_FEEDS, OIL_THESIS
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.jobs import enqueue, run_pending
from platform_app.core.testing import make_row


def expected_seed_news_items() -> int:
    """RSS fixture items plus one item per browser fixture (the seeded inbox)."""
    from platform_app.apps.worlddata.browser import DEMO_BROWSER_FIXTURES
    n = 0
    for name in DEMO_FEED_FIXTURES.values():
        n += len(parse_rss((FIXTURE_DIR / name).read_text(encoding="utf-8")))
    return n + len(DEMO_BROWSER_FIXTURES)


def test_parse_rss_fixture_techmeme():
    xml = (FIXTURE_DIR / "techmeme.xml").read_text()
    items = parse_rss(xml)
    assert len(items) == 2
    assert items[0]["title"].startswith("Fixture:")
    assert items[0]["guid"] == "tm-fixture-oil-1"
    assert items[0]["published_at"] is not None


def test_seed_demo_feeds_and_news_once(app, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    seed()
    db.session.commit()
    feeds = db.session.execute(db.select(Feed)).scalars().all()
    assert len(feeds) == len(DEMO_FEEDS)
    assert sum(1 for f in feeds if f.kind == "browser_page") == 1
    assert {f.url for f in feeds} == {u for _n, _k, u, _p in DEMO_FEEDS}
    items = db.session.execute(db.select(NewsItem)).scalars().all()
    assert len(items) == expected_seed_news_items()
    assert all(i.fingerprint for i in items)
    # oil thesis still seeded
    from platform_app.apps.worlddata.models.thesis import Thesis
    assert db.session.execute(
        db.select(Thesis).where(Thesis.title == OIL_THESIS["title"])).scalar_one()


def test_ingest_dedupes_by_fingerprint(app, db):
    feed = make_row(Feed, name="Dup", kind="rss",
                    url="https://www.techmeme.com/feed.xml", enabled=True, poll_minutes=60)
    body = (FIXTURE_DIR / "techmeme.xml").read_bytes()
    assert ingest_feed(feed, body=body)["added"] == 2
    assert ingest_feed(feed, body=body)["added"] == 0
    assert db.session.execute(
        db.select(db.func.count(NewsItem.id)).where(NewsItem.feed_id == feed.id)).scalar() == 2


def test_poll_job_uses_fake_transport(app, db):
    feed = make_row(Feed, name="Fake poll", kind="rss",
                    url="https://www.techmeme.com/feed.xml", enabled=True, poll_minutes=60)
    fake = FakeTransport()
    fake.add("/feed.xml", body=(FIXTURE_DIR / "techmeme.xml").read_bytes(),
             headers={"content-type": "application/rss+xml"})
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep
    # Force network path: clear fixture short-circuit by pretending network allowed
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    out = poll_due_feeds()
    assert out["feeds"] == 1 and out["added"] == 2 and out["errors"] == 0
    assert fake.calls and fake.calls[0][1].endswith("/feed.xml")
    enqueue("poll_worlddata_feeds", feed_id=feed.id, trigger="test")
    # second poll adds 0
    assert run_pending() == 1
    assert db.session.execute(
        db.select(db.func.count(NewsItem.id)).where(NewsItem.feed_id == feed.id)).scalar() == 2


def test_api_feeds_and_news_scopes(client, scoped_token, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    hr = scoped_token(["worlddata:read"], ceiling="viewer")
    feeds = client.get("/api/v1/feeds", headers=hr)
    assert feeds.status_code == 200 and len(feeds.json) == len(DEMO_FEEDS)
    news = client.get("/api/v1/news-items", headers=hr)
    assert news.status_code == 200 and len(news.json) == expected_seed_news_items()
    assert client.get("/api/v1/feeds", headers=scoped_token(["commodities:read"])).status_code == 403
    hw = scoped_token(["worlddata:write"], ceiling="member")
    created = client.post("/api/v1/feeds", json={
        "name": "Extra", "kind": "rss", "url": "https://example.test/extra.xml",
        "enabled": True, "poll_minutes": 120}, headers=hw)
    assert created.status_code == 201, created.json


def test_workspace_isolation_feeds(client, login, viewer, make_workspace, scoped_token):
    other = make_workspace("other-wd-feeds")
    theirs = make_row(Feed, name="Theirs", kind="rss", url="https://example.test/t.xml",
                      workspace_id=other.id)
    make_row(NewsItem, feed_id=theirs.id, title="Secret", fingerprint="x" * 64,
             workspace_id=other.id)
    login(viewer)
    hr = scoped_token(["worlddata:read"])
    assert client.get(f"/api/v1/feeds/{theirs.id}", headers=hr).status_code == 404
    ids = [f["id"] for f in client.get("/api/v1/feeds", headers=hr).json]
    assert theirs.id not in ids


def test_fingerprint_stable():
    a = fingerprint_for(1, guid="g1", link="http://x", title="T")
    b = fingerprint_for(1, guid="g1", link="http://other", title="Other")
    assert a == b and len(a) == 64


def test_fixtures_cover_demo_urls():
    for url, name in DEMO_FEED_FIXTURES.items():
        assert (FIXTURE_DIR / name).is_file(), name
        assert url in {u for _n, _k, u, _p in DEMO_FEEDS}
