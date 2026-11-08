"""Migration 0038_wd_feed_demo: is_demo marker backfill and fixture item cleanup on real rows.

The database at 0037 is filled the way c80b2bb code paths left it: demo seed feeds with their
fixture items, plus real rows (a starter-like EIA row and a member's own feed) that picked up
fixture items through the old URL based fixture lookup, plus one genuine item."""
from datetime import datetime

import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV, HEAD = "0037_opp_opportunities", "0038_wd_feed_demo"
EIA = "https://www.eia.gov/rss/todayinenergy.xml"
TM = "https://www.techmeme.com/feed.xml"
PAGE = "https://www.eia.gov/todayinenergy/"
FIX_EIA = ("https://example.test/eia/pet-status", "https://example.test/eia/diesel-update",
           "https://example.test/eia/brent-wti")
FIX_TM = ("https://example.test/techmeme/oil-inventories", "https://example.test/techmeme/diesel-cracks")


@pytest.fixture()
def app_at_prev(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'wd.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def _feed(ws, name, kind, url):
    db.session.execute(text(
        "INSERT INTO wd_feeds (workspace_id, name, kind, url, enabled, poll_minutes, created_at) "
        "VALUES (:ws, :n, :k, :u, 1, 60, :t)"), {"ws": ws, "n": name, "k": kind, "u": url, "t": datetime(2026, 10, 1)})
    return db.session.execute(text("SELECT max(id) FROM wd_feeds")).scalar()


def _item(ws, feed_id, url, n):
    db.session.execute(text(
        "INSERT INTO wd_news_items (workspace_id, feed_id, title, url, fetched_at, fingerprint, created_at) "
        "VALUES (:ws, :f, :t, :u, :at, :fp, :at)"),
        {"ws": ws, "f": feed_id, "t": f"item {n}", "u": url, "at": datetime(2026, 10, 1), "fp": f"fp-{feed_id}-{n}"})


def _urls(feed_id):
    return sorted(db.session.execute(text("SELECT url FROM wd_news_items WHERE feed_id = :f"), {"f": feed_id}).scalars())


def _seed_like_c80b2bb():
    ws = db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()
    ids = {
        "demo_tm": _feed(ws, "Techmeme (demo fixture)", "rss", TM),
        "demo_eia": _feed(ws, "EIA Today in Energy (demo fixture)", "rss", EIA),
        "demo_page": _feed(ws, "EIA Today in Energy page (browser fixture)", "browser_page", PAGE),
        "real_eia": _feed(ws, "EIA Today in Energy", "rss", EIA),
        "mine_tm": _feed(ws, "Techmeme (fixture fan)", "rss", TM),  # not an exact demo name
    }
    n = 0
    for key, links in (("demo_tm", FIX_TM), ("demo_eia", FIX_EIA), ("real_eia", FIX_EIA), ("mine_tm", FIX_TM)):
        for link in links:
            n += 1
            _item(ws, ids[key], link, n)
    _item(ws, ids["demo_page"], PAGE, 99)
    _item(ws, ids["real_eia"], "https://www.eia.gov/todayinenergy/detail.php?id=1", 100)  # genuine
    db.session.commit()
    return ids


def test_0038_marks_only_demo_rows_and_cleans_real_rows(app_at_prev):
    ids = _seed_like_c80b2bb()
    flask_migrate.upgrade(revision=HEAD)
    db.session.remove()
    demo = dict(db.session.execute(text("SELECT id, is_demo FROM wd_feeds")).all())
    assert {k for k, v in ids.items() if demo[v]} == {"demo_tm", "demo_eia", "demo_page"}
    assert _urls(ids["demo_tm"]) == sorted(FIX_TM) and _urls(ids["demo_eia"]) == sorted(FIX_EIA)
    assert _urls(ids["demo_page"]) == [PAGE]
    assert _urls(ids["real_eia"]) == ["https://www.eia.gov/todayinenergy/detail.php?id=1"]
    assert _urls(ids["mine_tm"]) == []
    before = db.session.execute(text("SELECT count(*) FROM wd_news_items")).scalar()
    flask_migrate.upgrade(revision=HEAD)  # rerun: no-op
    db.session.remove()
    assert db.session.execute(text("SELECT count(*) FROM wd_news_items")).scalar() == before

    flask_migrate.downgrade(revision=PREV)
    db.session.remove()
    assert "is_demo" not in {c["name"] for c in inspect(db.engine).get_columns("wd_feeds")}
    flask_migrate.upgrade(revision=HEAD)
    db.session.remove()
    assert "is_demo" in {c["name"] for c in inspect(db.engine).get_columns("wd_feeds")}


def test_0038_demo_fixtures_still_work_after_upgrade(app_at_prev):
    ids = _seed_like_c80b2bb()
    flask_migrate.upgrade(revision=HEAD)
    db.session.remove()
    from platform_app.apps.worlddata import seed
    from platform_app.apps.worlddata.models.feed import Feed
    from platform_app.apps.worlddata.rss import ingest_feed
    seed()  # demo seed again on the upgraded database: matches the marked rows, adds no feed
    db.session.commit()
    assert db.session.execute(text("SELECT count(*) FROM wd_feeds")).scalar() == len(ids)
    out = ingest_feed(db.session.get(Feed, ids["demo_eia"]), commit=True)
    assert not out.get("error") and out["added"] == 0
    out = ingest_feed(db.session.get(Feed, ids["real_eia"]), commit=True)
    assert out["added"] == 0 and "network off" in out["error"]  # real row: no fixture, no fetch


def test_0038_is_the_single_head_on_0037():
    app = create_app("testing")
    with app.app_context():
        from alembic.script import ScriptDirectory
        script = ScriptDirectory.from_config(app.extensions["migrate"].migrate.get_config())
        assert script.get_heads() == [HEAD]
        assert script.get_revision(HEAD).down_revision == PREV
