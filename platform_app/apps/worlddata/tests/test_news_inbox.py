"""News inbox attach + feeds manage UI (W1.7)."""
from platform_app.apps.worlddata.models.evidence import Evidence
from platform_app.apps.worlddata.models.feed import Feed
from platform_app.apps.worlddata.models.news_item import NewsItem
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.apps.worlddata.seed_data import DEMO_FEEDS, OIL_THESIS
from platform_app.apps.worlddata.tests.test_feeds_news import expected_seed_news_items
from platform_app.core.testing import make_row


def test_news_inbox_lists_seeded_items(client, login, viewer, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/worlddata/news/").get_data(as_text=True)
    assert 'data-news-inbox' in html and 'data-news-list' in html
    assert html.count('data-row="news-item"') == expected_seed_news_items()
    assert 'data-attach-form' not in html  # viewer


def test_member_attach_news_creates_evidence(client, login, member, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    thesis = db.session.execute(
        db.select(Thesis).where(Thesis.title == OIL_THESIS["title"])).scalar_one()
    item = db.session.execute(db.select(NewsItem).limit(1)).scalar_one()
    login(member)
    r = client.post(f"/worlddata/news/{item.id}/attach", data={
        "thesis_id": str(thesis.id), "stance": "support", "claim_id": "",
    }, follow_redirects=False)
    assert r.status_code in (302, 200), (r.status_code, r.data[:200])
    ev = db.session.execute(
        db.select(Evidence).where(
            Evidence.source_type == "news", Evidence.thesis_id == thesis.id,
            Evidence.title == item.title)).scalars().all()
    assert len(ev) >= 1
    assert ev[0].stance == "support" and ev[0].url == item.url


def test_feeds_list_viewer_and_member(client, login, member, viewer, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/worlddata/feeds/").get_data(as_text=True)
    assert 'data-feeds-list' in html and html.count('data-row="feed"') == len(DEMO_FEEDS)
    assert 'data-create-form="feed"' not in html


def test_member_can_toggle_feed(client, login, member, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    login(member)
    html = client.get("/worlddata/feeds/").get_data(as_text=True)
    assert 'data-create-form="feed"' in html
    feed = db.session.execute(db.select(Feed).limit(1)).scalar_one()
    was = feed.enabled
    client.post(f"/worlddata/feeds/{feed.id}/edit", data={
        "name": feed.name, "poll_minutes": str(feed.poll_minutes),
        "enabled": "0" if was else "1",
    })
    db.session.refresh(feed)
    assert feed.enabled is (not was)


def test_news_workspace_isolation(client, login, member, make_workspace):
    other = make_workspace("other-wd-news")
    feed = make_row(Feed, name="Theirs", kind="rss", url="https://example.test/x.xml",
                    workspace_id=other.id)
    item = make_row(NewsItem, feed_id=feed.id, title="Secret news", fingerprint="a" * 64,
                    workspace_id=other.id)
    login(member)
    html = client.get("/worlddata/news/").get_data(as_text=True)
    assert "Secret news" not in html
    assert f'data-id="{item.id}"' not in html
    assert client.post(f"/worlddata/news/{item.id}/attach", data={
        "thesis_id": "1", "stance": "support",
    }).status_code == 404


def test_nav_includes_news_and_feeds(client, login, viewer):
    login(viewer)
    html = client.get("/worlddata/").get_data(as_text=True)
    assert "/worlddata/news/" in html and "/worlddata/feeds/" in html
