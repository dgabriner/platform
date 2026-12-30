"""Migration 0024_p30_watchlists_alerts: additive (five new tables plus a backfill of
Commodities Tracker thresholds into core alert rules). Runs up, down and up again through the
real migrations/env.py on a seeded SQLite file: existing rows and links (series, observations,
workspaces, memberships, commodities with their thresholds) survive every step, the rules are
recreated from the columns after the second upgrade, new alert rows can hang off them, and
foreign keys stay ON."""
from datetime import date

import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0023_p27_http_cache"
HEAD = "0024_p30_watchlists_alerts"
NEW_TABLES = {"watchlists", "watchlist_items", "alert_rules", "alert_events", "notifications"}


@pytest.fixture()
def app_at_prev(tmp_path):
    """SQLite file at 0023 with series, observations, a second workspace, a member and
    commodities (one linked with both thresholds, one linked with one, one unlinked)."""
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'p30.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        with db.engine.begin() as conn:
            conn.execute(text("INSERT INTO workspaces (id, slug, name, created_at) "
                              "VALUES (2, 'ws-b', 'B', '2026-01-01 00:00:00')"))
            conn.execute(text("INSERT INTO users (id, email, name, password_hash, role, active, created_at) "
                              "VALUES (1, 'u@test.local', 'u', 'x', 'viewer', 1, '2026-01-01 00:00:00')"))
            conn.execute(text("INSERT INTO memberships (user_id, workspace_id, role, created_at) "
                              "VALUES (1, 2, 'member', '2026-01-01 00:00:00')"))
            conn.execute(text("INSERT INTO series (id, source, external_id, title, units, frequency, metadata, "
                              "created_at) VALUES (1, 'fake', 'W', 'Wheat', '', '', '{}', '2026-01-01 00:00:00')"))
            for d, v in ((date(2026, 1, 1), 7.0), (date(2026, 1, 2), 9.0)):
                conn.execute(text("INSERT INTO observations (series_id, date, value, updated_at) "
                                  "VALUES (1, :d, :v, '2026-01-02 00:00:00')"), {"d": d, "v": v})
            ws_default = conn.execute(text("SELECT id FROM workspaces WHERE slug = 'default'")).scalar()
            for cid, ws, sid, above, below in ((1, ws_default, 1, 8.0, 5.0), (2, 2, 1, None, 6.5),
                                               (3, ws_default, None, 3.0, None)):
                conn.execute(text(
                    "INSERT INTO cmd_commodities (id, workspace_id, name, category, unit, series_id, watching, "
                    "alert_above, alert_below, created_at) VALUES (:id, :ws, :name, 'g', 'u', :sid, 1, :a, :b, "
                    "'2026-01-01 00:00:00')"),
                    {"id": cid, "ws": ws, "name": f"C{cid}", "sid": sid, "a": above, "b": below})
        yield app
        db.session.remove()


def _snapshot():
    q = {
        "series": "SELECT id, source, external_id FROM series",
        "observations": "SELECT series_id, date, value FROM observations",
        "workspaces": "SELECT id, slug FROM workspaces",
        "memberships": "SELECT user_id, workspace_id, role FROM memberships",
        "cmd_commodities": "SELECT id, workspace_id, series_id, alert_above, alert_below FROM cmd_commodities",
    }
    return {t: sorted(tuple(r) for r in db.session.execute(text(sql))) for t, sql in q.items()}


def _rules():
    return sorted(tuple(r) for r in db.session.execute(text(
        "SELECT managed_ref, workspace_id, series_id, kind, threshold, enabled, armed, managed_by "
        "FROM alert_rules")))


def _expected_rules(ws_default):
    return [("cmd_commodities:1:above", ws_default, 1, "above", 8.0, 1, 1, "commodities"),
            ("cmd_commodities:1:below", ws_default, 1, "below", 5.0, 1, 1, "commodities"),
            ("cmd_commodities:2:below", 2, 1, "below", 6.5, 1, 1, "commodities")]


def _fk_ok():
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1


def test_0024_up_down_up_keeps_rows_and_backfills_rules(app_at_prev):
    before = _snapshot()
    assert all(before.values())
    ws_default = db.session.execute(text("SELECT id FROM workspaces WHERE slug = 'default'")).scalar()
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert NEW_TABLES <= set(inspect(db.engine).get_table_names())
    assert _snapshot() == before
    assert _rules() == _expected_rules(ws_default)      # unlinked commodity 3 has no rule
    # child rows on the new tables: an event, a notification, a watchlist with an item
    with db.engine.begin() as conn:
        rid = conn.execute(text("SELECT id FROM alert_rules WHERE managed_ref = 'cmd_commodities:2:below'")).scalar()
        conn.execute(text("INSERT INTO alert_events (workspace_id, rule_id, series_id, observation_date, value, "
                          "message, created_at) VALUES (2, :r, 1, '2026-01-02', 9.0, 'm', '2026-01-02 00:00:00')"),
                     {"r": rid})
        conn.execute(text("INSERT INTO notifications (workspace_id, user_id, kind, title, body, alert_event_id, "
                          "created_at) VALUES (2, 1, 'alert', 't', 'b', 1, '2026-01-02 00:00:00')"))
        conn.execute(text("INSERT INTO watchlists (id, workspace_id, name, created_at) "
                          "VALUES (1, 2, 'L', '2026-01-02 00:00:00')"))
        conn.execute(text("INSERT INTO watchlist_items (workspace_id, watchlist_id, series_id, created_at) "
                          "VALUES (2, 1, 1, '2026-01-02 00:00:00')"))
    _fk_ok()
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    assert not NEW_TABLES & set(inspect(db.engine).get_table_names())
    assert _snapshot() == before                          # commodities keep their thresholds
    _fk_ok()
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)                  # 0024 only; 0025 (armed) has its own test
    assert _snapshot() == before
    assert _rules() == _expected_rules(ws_default)        # recreated from the kept columns
    _fk_ok()


def test_0024_is_followed_by_a_single_head(app_at_prev):
    from alembic.script import ScriptDirectory
    from flask import current_app
    cfg = current_app.extensions["migrate"].migrate.get_config()
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["0049_ash_pose_details"]  # test-change: ashtanga pose details 0049 is the new single head (was 0048)
    assert script.get_revision("0025_p31_managed_rules_armed").down_revision == HEAD
    assert script.get_revision("0026_wd_worlddata").down_revision == "0025_p31_managed_rules_armed"
    assert script.get_revision("0027_wd_feeds_news").down_revision == "0026_wd_worlddata"
    assert script.get_revision("0028_wd_related_theses").down_revision == "0027_wd_feeds_news"
    assert script.get_revision("0029_pf_transactions").down_revision == "0028_wd_related_theses"
    assert script.get_revision("0030_re_watch_changes").down_revision == "0029_pf_transactions"
    assert script.get_revision("0031_meal_c8_foods_plan_shop").down_revision == "0030_re_watch_changes"
    assert script.get_revision("0032_pb_areas_priority").down_revision == "0031_meal_c8_foods_plan_shop"
    assert script.get_revision("0033_re_drive_minutes").down_revision == "0032_pb_areas_priority"
    assert script.get_revision("0034_pf_cmd_pro").down_revision == "0033_re_drive_minutes"
    assert script.get_revision("0035_subject_alerts_signal").down_revision == "0034_pf_cmd_pro"
    assert script.get_revision("0036_user_settings").down_revision == "0035_subject_alerts_signal"
    assert script.get_revision("0037_opp_opportunities").down_revision == "0036_user_settings"
    assert script.get_revision("0038_wd_feed_demo").down_revision == "0037_opp_opportunities"
    assert script.get_revision("0039_brk_brokerage").down_revision == "0038_wd_feed_demo"
    assert script.get_revision("0040_cmd_procurement").down_revision == "0039_brk_brokerage"
    assert script.get_revision("0041_pf_research_terminal").down_revision == "0040_cmd_procurement"
    assert script.get_revision("0047_brk_negotiations").down_revision == "0041_pf_research_terminal"
    assert script.get_revision("0042_re_acquisition_workbench").down_revision == "0047_brk_negotiations"
    assert script.get_revision("0043_opp_engine").down_revision == "0042_re_acquisition_workbench"
    assert script.get_revision("0044_meal_kitchen").down_revision == "0043_opp_engine"
    assert script.get_revision("0045_pb_os_links").down_revision == "0044_meal_kitchen"
    assert script.get_revision("0046_wd_research_os").down_revision == "0045_pb_os_links"
