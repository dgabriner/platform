"""connect-keyless: schedule-catalog, tick feed polls, real feeds, real Commodities rows.

Recorded HTTP only (FakeTransport). Any request without a matching route fails, so a test
that would reach the real network cannot pass."""
import os
from datetime import datetime, timedelta, timezone

import pytest

from platform_app.apps.worlddata.models.feed import Feed
from platform_app.apps.worlddata.models.news_item import NewsItem
from platform_app.apps.worlddata.seed_data import REAL_FEEDS
from platform_app.core import registry
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.data.catalog_schedules import schedule_catalog
from platform_app.core.data.refresh import refresh_series
from platform_app.core.data.sources_refresh import CATALOG
from platform_app.core.jobs import tick
from platform_app.core.models import IngestRun, Job, Observation, Series, SeriesSchedule

HERE = os.path.dirname(__file__)
PINK = os.path.join(HERE, "fixtures", "pinksheet", "monthly_sample.xlsx")
BLS = os.path.join(HERE, "fixtures", "bls", "v1_CUUR0000SA0.json")
RSS_DIR = os.path.join(os.path.dirname(HERE), "platform_app", "apps", "worlddata", "fixtures", "rss")
KEYLESS = {f"{s.source}:{s.external_id}" for s in CATALOG if s.source in ("bls", "pinksheet")}


def _transport(app, *, pink_status=200, eia_status=200):
    t = FakeTransport()
    with open(PINK, "rb") as fh:
        t.add("/CMO-Historical-Data-Monthly.xlsx", status=pink_status, body=fh.read())
    with open(BLS, "rb") as fh:
        cpi = fh.read()
    t.add("/publicAPI/v1/timeseries/data/CUUR0000SA0", body=cpi)
    t.add("/publicAPI/v1/timeseries/data/LNS14000000", body=cpi.replace(b"CUUR0000SA0", b"LNS14000000"))
    with open(os.path.join(RSS_DIR, "eia_today_in_energy.xml"), "rb") as fh:
        t.add("/rss/todayinenergy.xml", status=eia_status, body=fh.read())
    with open(os.path.join(RSS_DIR, "techmeme.xml"), "rb") as fh:
        t.add("/feed.xml", body=fh.read())
    app.extensions["connector_transport"] = t
    app.extensions["connector_sleep"] = t.sleep
    return t


def _counts(db):
    return tuple(db.session.execute(db.select(db.func.count(m.id))).scalar()
                 for m in (Series, SeriesSchedule, Feed))


def _scheds(db):
    rows = db.session.execute(db.select(Series, SeriesSchedule).join(
        SeriesSchedule, SeriesSchedule.series_id == Series.id)).all()
    return {s.key: sc for s, sc in rows}


def test_network_off_creates_paused_rows_without_fetching_and_is_idempotent(app, db):
    assert app.config["CONNECTOR_ALLOW_NETWORK"] is False
    t = _transport(app)
    first = schedule_catalog()
    assert first["network_on"] is False
    actions = {r["key"]: r["action"] for r in first["rows"]}
    assert {k for k, a in actions.items() if a == "created_paused"} == KEYLESS
    assert all(a == "skipped" for k, a in actions.items() if k not in KEYLESS)  # no keys set
    scheds = _scheds(db)
    assert set(scheds) == KEYLESS and not any(s.enabled for s in scheds.values())
    feeds = db.session.execute(db.select(Feed)).scalars().all()
    assert {f.url for f in feeds} == {u for _n, _k, u, _m in REAL_FEEDS}
    assert not any(f.enabled for f in feeds) and not any("fixture" in f.name for f in feeds)
    before = _counts(db)
    again = schedule_catalog(resume=True)  # resume does nothing while network is off
    assert _counts(db) == before
    assert {r["action"] for r in again["rows"] if r["key"] in KEYLESS} == {"paused"}
    assert t.calls == [] and db.session.execute(db.select(db.func.count(Observation.id))).scalar() == 0


def test_network_on_enables_daily_and_rerun_is_unchanged(app, db):
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    t = _transport(app)
    schedule_catalog()
    scheds = _scheds(db)
    assert set(scheds) == KEYLESS
    assert all(s.enabled and s.interval_seconds == 86400 for s in scheds.values())
    before = _counts(db)
    again = schedule_catalog()
    assert _counts(db) == before
    assert {r["action"] for r in again["rows"] if r["key"] in KEYLESS} == {"unchanged"}
    assert t.calls == []  # schedule-catalog never fetches


def test_paused_stays_paused_without_resume(app, db):
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    _transport(app)
    schedule_catalog()
    cpi = _scheds(db)["bls:CUUR0000SA0"]
    cpi.enabled = False
    db.session.commit()
    assert {r["key"]: r["action"] for r in schedule_catalog()["rows"]}["bls:CUUR0000SA0"] == "paused"
    assert not _scheds(db)["bls:CUUR0000SA0"].enabled
    assert {r["key"]: r["action"] for r in schedule_catalog(resume=True)["rows"]}["bls:CUUR0000SA0"] == "resumed"
    assert _scheds(db)["bls:CUUR0000SA0"].enabled


def test_keyed_source_scheduled_only_with_key(app, db):
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    _transport(app)
    assert "fred:DGS10" not in _scheds(db) and not any(
        r["key"].startswith("fred:") and r["action"] != "skipped" for r in schedule_catalog()["rows"])
    app.config["FRED_API_KEY"] = "test-placeholder"
    schedule_catalog()
    assert "fred:DGS10" in _scheds(db)


def test_interval_floor(app, db):
    with pytest.raises(ValueError):
        schedule_catalog("1h")


def test_cli_schedule_catalog(app, db):
    _transport(app)
    out = app.test_cli_runner().invoke(args=["data", "schedule-catalog"])
    assert out.exit_code == 0, out.output
    assert "network off" in out.output and "schedule-catalog:" in out.output
    bad = app.test_cli_runner().invoke(args=["data", "schedule-catalog", "--every", "30m"])
    assert bad.exit_code != 0


def test_tick_feed_poll_is_noop_with_network_off(app, db):
    t = _transport(app)
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    schedule_catalog()  # feeds enabled
    app.config["CONNECTOR_ALLOW_NETWORK"] = False
    out = tick()
    assert {"app": "worlddata", "feeds": "network_off"} in out["apps"]
    assert db.session.execute(db.select(Job).filter_by(name="poll_worlddata_feeds")).first() is None
    assert not any("feed.xml" in c[1] or "todayinenergy" in c[1] for c in t.calls)


def test_tick_refreshes_then_does_not_refetch_inside_interval(app, db):
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    t = _transport(app)
    schedule_catalog()
    assert tick()["refreshes"] == 0  # first run is one interval out
    from platform_app.core.data.sources_refresh import refresh_enabled_sources
    assert refresh_enabled_sources(hooks=False)["failed"] == []  # the documented first pull
    now = datetime.now(timezone.utc) + timedelta(days=1, minutes=1)
    first = tick(now)
    assert first["errors"] == [] and first["refreshes"] == len(KEYLESS)
    assert {"app": "worlddata", "feeds": "queued"} in first["apps"]
    runs = db.session.execute(db.select(IngestRun).filter_by(trigger="schedule")).scalars().all()
    assert len(runs) == len(KEYLESS) and all(r.status == "ok" for r in runs)
    assert db.session.execute(db.select(db.func.count(NewsItem.id))).scalar() > 0
    calls = len(t.calls)
    second = tick(now + timedelta(minutes=15))
    assert second["refreshes"] == 0 and second["errors"] == []
    assert len(t.calls) == calls  # series not due, feeds inside their poll interval
    same_slot = tick(now)
    assert {"app": "worlddata", "feeds": "exists"} in same_slot["apps"]


def test_bad_feed_logged_others_continue_and_backs_off(app, db):
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    t = _transport(app, eia_status=500)
    schedule_catalog()
    from platform_app.apps.worlddata.rss import poll_due_feeds
    eia = db.session.execute(db.select(Feed).filter(Feed.url.like("%eia.gov%"))).scalar_one()
    db.session.add(NewsItem(workspace_id=eia.workspace_id, feed_id=eia.id, title="kept",
                            fingerprint="kept-1", fetched_at=datetime(2026, 1, 1)))
    db.session.commit()
    out = poll_due_feeds()
    assert out["feeds"] == 2 and out["errors"] == 1 and out["added"] > 0
    db.session.refresh(eia)
    assert eia.last_error and "500" in eia.last_error
    assert db.session.execute(db.select(NewsItem).filter_by(fingerprint="kept-1")).scalar_one()
    calls = len(t.calls)
    assert poll_due_feeds()["feeds"] == 0 and len(t.calls) == calls  # backoff inside interval
    later = datetime.utcnow() + timedelta(hours=7)
    assert eia in __import__("platform_app.apps.worlddata.rss", fromlist=["x"]).feeds_due(now=later)


def test_failed_series_pull_keeps_stored_data_and_others_run(app, db):
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    _transport(app)
    schedule_catalog()
    from platform_app.core.data.sources_refresh import refresh_enabled_sources
    refresh_enabled_sources(hooks=False)
    brent = db.session.execute(db.select(Series).filter_by(source="pinksheet", external_id="CRUDE_BRENT")).scalar_one()
    kept = db.session.execute(db.select(db.func.count(Observation.id)).filter_by(series_id=brent.id)).scalar()
    assert kept > 0
    _transport(app, pink_status=500)
    run = refresh_series(brent, trigger="cli", full=True)
    assert run.status != "ok"
    assert db.session.execute(db.select(db.func.count(Observation.id)).filter_by(series_id=brent.id)).scalar() == kept
    report = refresh_enabled_sources(hooks=False)  # pink sheet down: BLS still refreshes
    assert {"bls:CUUR0000SA0", "bls:LNS14000000"} <= {r["key"] for r in report["ok"]}


def test_commodities_real_path_never_schedules_or_mixes_fake_rows(app, db):
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.apps.commodities.starter import load as starter_load
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    _transport(app)
    registry.app_package("commodities").seed()  # demo rows, "(fake)" names
    starter_load()
    db.session.commit()
    report = schedule_catalog()
    lines = [ln for h in report["hooks"] for ln in h.get("lines", []) if ln.startswith("commodities ")]
    assert lines and not any(":FAKE" in ln.upper() for ln in lines)
    for c in db.session.execute(db.select(Commodity)).scalars():
        series = db.session.get(Series, c.series_id) if c.series_id else None
        fake = series is None or series.source == "fake" or (series.meta or {}).get("example")
        if fake:
            assert "(fake)" in c.name.lower(), c.name  # fake numbers are always labeled
        else:
            assert "fake" not in c.name.lower()
    scheduled = {s.series_id for s in db.session.execute(db.select(SeriesSchedule)).scalars()}
    fake_ids = {s.id for s in db.session.execute(db.select(Series).filter_by(source="fake")).scalars()}
    assert not scheduled & fake_ids
    before = _counts(db)
    schedule_catalog()
    assert _counts(db) == before


def test_demo_feeds_kept_and_real_rows_are_separate(app, db):
    registry.app_package("worlddata").seed()
    db.session.commit()
    demo = {f.id: (f.name, f.url) for f in db.session.execute(db.select(Feed)).scalars()}
    assert all(f.is_demo for f in db.session.execute(db.select(Feed)).scalars())
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    _transport(app)
    schedule_catalog()
    schedule_catalog()  # rerun adds nothing
    rows = db.session.execute(db.select(Feed)).scalars().all()
    assert {f.id: (f.name, f.url) for f in rows if f.is_demo} == demo  # demo rows untouched
    real = [f for f in rows if not f.is_demo]
    assert sorted(f.url for f in real) == sorted(u for _n, _k, u, _m in REAL_FEEDS)
    assert not any("fixture" in f.name for f in real)


def _items(db, feed):
    return db.session.execute(db.select(NewsItem).filter_by(feed_id=feed.id)).scalars().all()


def _real_feeds_net_off(app, db):
    """Real rows created with network on, then network turned off. Returns (transport, feeds)."""
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    t = _transport(app)
    schedule_catalog()
    app.config["CONNECTOR_ALLOW_NETWORK"] = False
    return t, db.session.execute(db.select(Feed).filter_by(is_demo=False)).scalars().all()


def test_real_rows_poll_zero_items_with_network_off_manual_job(app, db):
    from platform_app.core.jobs import enqueue, run_pending
    t, feeds = _real_feeds_net_off(app, db)
    for f in feeds:
        enqueue("poll_worlddata_feeds", feed_id=f.id, trigger="test")
    enqueue("poll_worlddata_feeds", trigger="test")  # the all-due path too
    run_pending()
    for f in feeds:
        db.session.refresh(f)
        assert _items(db, f) == [] and "network off" in (f.last_error or "")
    assert t.calls == []


def test_real_rows_poll_zero_items_with_network_off_api_route(app, db, client, scoped_token):
    t, feeds = _real_feeds_net_off(app, db)
    hw = scoped_token(["worlddata:write"], ceiling="member")
    for f in feeds:
        r = client.post(f"/api/v1/feeds/{f.id}/poll", headers=hw)
        assert r.status_code == 200 and r.json["added"] == 0 and "network off" in r.json["error"]
        assert _items(db, f) == []
    assert t.calls == []


def test_demo_rows_never_fetch_real_items(app, db):
    from platform_app.apps.worlddata.rss import ingest_feed
    registry.app_package("worlddata").seed()
    db.session.commit()
    app.config.update(CONNECTOR_ALLOW_NETWORK=True, WORLDDATA_BROWSER_LIVE_FETCH=True)
    t = _transport(app)
    for f in db.session.execute(db.select(Feed).filter_by(is_demo=True)).scalars().all():
        before = {i.url for i in _items(db, f)}
        out = ingest_feed(f, commit=True)
        assert out.get("added") == 0 and not out.get("error"), out
        assert {i.url for i in _items(db, f)} == before
    assert t.calls == []  # network on, live browser on, transport ready: still no request


def test_demo_row_without_fixture_errors_not_fetches(app, db):
    from platform_app.apps.worlddata.rss import ingest_feed
    from platform_app.core.testing import make_row
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    t = _transport(app)
    f = make_row(Feed, name="odd demo", kind="rss", url="https://example.test/none.xml",
                 enabled=True, poll_minutes=60, is_demo=True)
    out = ingest_feed(f, commit=True)
    assert out["added"] == 0 and "fixture" in out["error"] and t.calls == []


def test_real_row_with_network_on_never_reads_fixture(app, db):
    from platform_app.apps.worlddata.rss import ingest_feed
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    t = _transport(app)
    schedule_catalog()
    eia = db.session.execute(db.select(Feed).filter(
        Feed.is_demo.is_(False), Feed.url.like("%eia.gov%"))).scalar_one()
    t.routes = [r for r in t.routes if "todayinenergy" not in r["path"]]
    t.add("/rss/todayinenergy.xml", status=503)
    out = ingest_feed(eia, commit=True)
    assert out["added"] == 0 and "503" in out["error"] and _items(db, eia) == []


def test_pause_turns_off_schedules_and_real_feeds(app, db):
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    _transport(app)
    schedule_catalog()
    before = _counts(db)
    out = app.test_cli_runner().invoke(args=["data", "schedule-catalog", "--pause"])
    assert out.exit_code == 0, out.output
    assert _counts(db) == before
    assert not any(s.enabled for s in _scheds(db).values())
    assert not any(f.enabled for f in db.session.execute(db.select(Feed)).scalars())
    assert app.test_cli_runner().invoke(args=["data", "schedule-catalog", "--pause", "--resume"]).exit_code != 0


def test_resume_rolls_a_stale_next_run_forward(app, db):
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    _transport(app)
    schedule_catalog()
    sched = _scheds(db)["bls:CUUR0000SA0"]
    sched.enabled, sched.next_run_at = False, datetime(2026, 1, 1)
    fresh = _scheds(db)["bls:LNS14000000"]
    fresh.enabled, keep = False, fresh.next_run_at
    db.session.commit()
    schedule_catalog(resume=True)
    sched, fresh = _scheds(db)["bls:CUUR0000SA0"], _scheds(db)["bls:LNS14000000"]
    assert sched.enabled and sched.next_run_at > datetime.utcnow() + timedelta(hours=23)
    assert fresh.enabled and fresh.next_run_at == keep  # not stale: left as it was
    assert tick()["refreshes"] == 0


def test_one_raising_app_tick_hook_does_not_stop_the_others(app, db, monkeypatch):
    import platform_app.apps.commodities.refresh as cm_refresh

    def boom(*, now):
        raise RuntimeError("hook down")
    monkeypatch.setattr(cm_refresh, "tick", boom, raising=False)
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    _transport(app)
    out = tick()
    assert "apps:commodities" in out["errors"]
    assert {"app": "worlddata", "feeds": "queued"} in out["apps"]  # ran after the failing hook
    assert out["ran"] >= 1  # later steps still ran
    assert db.session.execute(db.select(Job).filter_by(name="poll_worlddata_feeds")).first() is not None


def test_disabled_app_tick_hook_is_skipped(app, db, monkeypatch):
    from platform_app.core import registry as reg
    real = reg.enabled_names
    monkeypatch.setattr(reg, "enabled_names", lambda app=None: [n for n in real(app) if n != "worlddata"])
    import platform_app.apps.worlddata.refresh as wd_refresh
    called = []
    monkeypatch.setattr(wd_refresh, "tick", lambda *, now: called.append(now) or {"app": "worlddata"})
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    _transport(app)
    out = tick()
    assert called == [] and out["errors"] == []
    assert not any(n.get("app") == "worlddata" for n in out["apps"])
    assert db.session.execute(db.select(Job).filter_by(name="poll_worlddata_feeds")).first() is None


def test_crashing_feed_does_not_stop_the_others(app, db, monkeypatch):
    from platform_app.apps.worlddata import rss
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    _transport(app)
    schedule_catalog()
    real_ingest = rss.ingest_feed

    def ingest(feed, **kw):
        if "eia.gov" in feed.url:
            raise RuntimeError("parser exploded")
        return real_ingest(feed, **kw)
    monkeypatch.setattr(rss, "ingest_feed", ingest)
    out = rss.poll_due_feeds()
    assert out["feeds"] == 2 and out["errors"] == 1 and out["added"] > 0
    eia = db.session.execute(db.select(Feed).filter(Feed.url.like("%eia.gov%"))).scalar_one()
    assert "parser exploded" in eia.last_error
    assert rss.poll_due_feeds()["feeds"] == 0  # crashed feed backs off too


def test_fake_name_alone_marks_a_commodity_fake(app, db):
    from platform_app.apps.commodities.refresh import is_fake_row
    real = Series(source="pinksheet", external_id="COCOA", meta={})
    assert is_fake_row(type("C", (), {"name": "Example Cocoa (fake)"})(), real)
    assert is_fake_row(type("C", (), {"name": "Example Cocoa (FAKE)"})(), real)
    assert not is_fake_row(type("C", (), {"name": "Cocoa"})(), real)


def test_fake_named_row_on_real_series_is_not_scheduled(app, db):
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.core.data.refresh import add_series
    from platform_app.core.workspaces import ensure_default_workspace
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    _transport(app)
    s, _c, _n = add_series("pinksheet", "COFFEE_ARABICA", fetch_metadata=False)
    db.session.add(Commodity(workspace_id=ensure_default_workspace().id, name="Example Coffee (fake)",
                             category="softs", unit="kg", series_source="pinksheet",
                             series_key="COFFEE_ARABICA", series_id=s.id, watching=True))
    db.session.commit()
    schedule_catalog()
    assert "pinksheet:COFFEE_ARABICA" not in _scheds(db)


def test_real_browser_live_off_never_reads_fixture(app, db):
    from platform_app.apps.worlddata.browser import ingest_browser_page
    from platform_app.core.testing import make_row
    app.config.update(CONNECTOR_ALLOW_NETWORK=True, WORLDDATA_BROWSER_LIVE_FETCH=False)
    transport = _transport(app)
    feed = make_row(Feed, name="Real energy page", kind="browser_page",
                    url="https://www.eia.gov/todayinenergy/", enabled=True,
                    poll_minutes=60, is_demo=False)
    result = ingest_browser_page(feed, commit=True)
    assert result["added"] == 0 and "live fetch is off" in result["error"]
    assert _items(db, feed) == [] and transport.calls == []


def test_seed_name_precedence_in_seed_and_real_lookup(app, db):
    from platform_app.core.testing import make_row
    from platform_app.apps.worlddata.seed_data import DEMO_FEEDS
    name, kind, url, minutes = DEMO_FEEDS[0]
    legacy = make_row(Feed, name=name, kind=kind, url=url, enabled=True,
                      poll_minutes=minutes, is_demo=False)
    legacy_id = legacy.id
    schedule_catalog()
    db.session.refresh(legacy)
    assert legacy.name == name and not legacy.is_demo
    real = db.session.execute(db.select(Feed).filter_by(url=url, is_demo=False)).scalars().all()
    assert any(row.name == "Techmeme" and row.id != legacy_id for row in real)
    registry.app_package("worlddata").seed()
    db.session.commit()
    db.session.refresh(legacy)
    assert legacy.is_demo
    demos = db.session.execute(db.select(Feed).filter_by(url=url, is_demo=True)).scalars().all()
    assert [row.id for row in demos] == [legacy_id]
    registry.app_package("worlddata").seed()
    db.session.commit()
    assert db.session.execute(db.select(Feed).filter_by(url=url, is_demo=True)).scalar_one().id == legacy_id
