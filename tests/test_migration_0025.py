"""Migration 0025_p31_managed_rules_armed (data only): managed rules without events get
`armed` from the latest value (crossed: false); rules with events and non-managed rules keep
their state. Runs up, down and up through the real migrations/env.py on a seeded SQLite file;
every row and link survives and foreign keys stay ON."""
import flask_migrate
import pytest
from sqlalchemy import text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0024_p30_watchlists_alerts"
HEAD = "0025_p31_managed_rules_armed"


@pytest.fixture()
def app_at_0024(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'p31.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        with db.engine.begin() as conn:
            ws = conn.execute(text("SELECT id FROM workspaces WHERE slug = 'default'")).scalar()
            conn.execute(text("INSERT INTO series (id, source, external_id, title, units, frequency, metadata, "
                              "created_at) VALUES (1, 'fake', 'W', 'W', '', '', '{}', '2026-01-01 00:00:00'), "
                              "(2, 'fake', 'E', 'Empty', '', '', '{}', '2026-01-01 00:00:00')"))
            conn.execute(text("INSERT INTO observations (series_id, date, value, updated_at) VALUES "
                              "(1, '2026-01-01', 20.0, '2026-01-02 00:00:00'), "
                              "(1, '2026-01-02', 9.0, '2026-01-02 00:00:00')"))      # latest 9
            # id, series, kind, threshold, managed_by
            for rid, sid, kind, thr, managed in (
                    (1, 1, "above", 8.0, "commodities"),   # crossed, no events -> disarmed
                    (2, 1, "below", 5.0, "commodities"),   # not crossed -> armed
                    (3, 1, "above", 8.0, "commodities"),   # crossed but has an event -> untouched
                    (4, 2, "above", 1.0, "commodities"),   # no observations -> armed
                    (5, 1, "below", 9.0, "commodities"),   # crossed at equality -> disarmed
                    (6, 1, "above", 8.0, None)):           # not managed -> untouched
                conn.execute(text(
                    "INSERT INTO alert_rules (id, workspace_id, name, series_id, kind, threshold, enabled, armed, "
                    "managed_by, managed_ref, created_at) VALUES (:id, :ws, '', :sid, :kind, :thr, 1, 1, :mb, "
                    ":ref, '2026-01-01 00:00:00')"),
                    {"id": rid, "ws": ws, "sid": sid, "kind": kind, "thr": thr, "mb": managed,
                     "ref": f"cmd_commodities:{rid}:{kind}" if managed else None})
            conn.execute(text("INSERT INTO alert_events (id, workspace_id, rule_id, series_id, observation_date, "
                              "value, message, created_at) VALUES (1, :ws, 3, 1, '2026-01-01', 20.0, 'm', "
                              "'2026-01-01 00:00:00')"), {"ws": ws})
        yield app
        db.session.remove()


def _armed():
    return dict(db.session.execute(text("SELECT id, armed FROM alert_rules ORDER BY id")).all())


def _rows():
    return {t: sorted(tuple(r) for r in db.session.execute(text(q))) for t, q in {
        "rules": "SELECT id, series_id, kind, threshold, enabled, managed_ref FROM alert_rules",
        "events": "SELECT id, rule_id, observation_date FROM alert_events",
        "observations": "SELECT series_id, date, value FROM observations"}.items()}


def _fk_ok():
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1


def test_0025_up_down_up(app_at_0024):
    before = _rows()
    assert _armed() == {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 1}
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert _armed() == {1: 0, 2: 1, 3: 1, 4: 1, 5: 0, 6: 1}
    assert _rows() == before
    _fk_ok()
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    assert _armed() == {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 1}
    assert _rows() == before
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert _armed() == {1: 0, 2: 1, 3: 1, 4: 1, 5: 0, 6: 1}
    assert _rows() == before
    _fk_ok()
