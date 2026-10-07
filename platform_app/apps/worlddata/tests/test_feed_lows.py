"""Parked Lows: API browser_page allowlist; create-form enabled checkbox respects unchecked."""
from platform_app.apps.worlddata.browser import BROWSER_ALLOWLIST
from platform_app.apps.worlddata.models.feed import Feed
from platform_app.core.extensions import db


def test_api_create_browser_page_rejects_non_allowlisted(client, scoped_token):
    hw = scoped_token(["worlddata:write"], ceiling="member")
    bad = client.post("/api/v1/feeds", json={
        "name": "Evil page", "kind": "browser_page",
        "url": "https://evil.example/page", "enabled": True, "poll_minutes": 60,
    }, headers=hw)
    assert bad.status_code == 400
    assert db.session.execute(db.select(Feed).where(Feed.name == "Evil page")).scalars().first() is None


def test_api_create_browser_page_allows_allowlisted(client, scoped_token):
    hw = scoped_token(["worlddata:write"], ceiling="member")
    url = sorted(BROWSER_ALLOWLIST)[0]
    ok = client.post("/api/v1/feeds", json={
        "name": "Ok page", "kind": "browser_page",
        "url": url, "enabled": True, "poll_minutes": 60,
    }, headers=hw)
    assert ok.status_code == 201, ok.get_json()
    assert ok.get_json()["url"] == url


def test_ui_create_feed_unchecked_enabled_stays_off(client, login, member):
    login(member)
    r = client.post("/worlddata/feeds/", data={
        "name": "Unchecked feed",
        "kind": "rss",
        "url": "https://www.techmeme.com/feed.xml",
        "poll_minutes": "60",
        # enabled omitted (unchecked checkbox)
    }, follow_redirects=True)
    assert r.status_code == 200
    feed = db.session.execute(db.select(Feed).where(Feed.name == "Unchecked feed")).scalar_one()
    assert feed.enabled is False


def test_ui_create_feed_checked_enabled_stays_on(client, login, member):
    login(member)
    r = client.post("/worlddata/feeds/", data={
        "name": "Checked feed",
        "kind": "rss",
        "url": "https://www.techmeme.com/feed.xml",
        "poll_minutes": "60",
        "enabled": "1",
    }, follow_redirects=True)
    assert r.status_code == 200
    feed = db.session.execute(db.select(Feed).where(Feed.name == "Checked feed")).scalar_one()
    assert feed.enabled is True
