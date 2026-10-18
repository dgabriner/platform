"""Migration 0035 (PR #12, was 0031_subject_alerts_signal) adds subject alert tables and columns via Alembic batch mode.

On SQLite the upgrade and downgrade rebuild wd_theses (parent of claims, evidence,
series links, and related edges) and notifications (copy, DROP, rename). Foreign keys
are off during the migration (migrations/env.py). Seeded children and an inbox row
must survive down to 0034 and back up, with foreign_keys left ON.
"""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0034_pf_cmd_pro"
HEAD = "0035_subject_alerts_signal"


@pytest.fixture()
def app_at_prev(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'p35.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        with db.engine.begin() as conn:
            ws = conn.execute(text("SELECT id FROM workspaces WHERE slug = 'default'")).scalar()
            conn.execute(text(
                "INSERT INTO users (id, email, name, password_hash, role, active, created_at) "
                "VALUES (1, 'u@test.local', 'u', 'x', 'driver', 1, '2026-01-01 00:00:00')"))
            conn.execute(text(
                "INSERT INTO series (id, source, external_id, title, units, frequency, metadata, "
                "created_at) VALUES (1, 'fake', 'W', 'Wheat', '', '', '{}', '2026-01-01 00:00:00')"))
            for tid, title in ((1, "Oil"), (2, "Rates")):
                conn.execute(text(
                    "INSERT INTO wd_theses (id, title, summary, status, domain, created_at, "
                    "workspace_id) VALUES (:id, :title, 's', 'open', 'macro', "
                    "'2026-01-01 00:00:00', :ws)"),
                    {"id": tid, "title": title, "ws": ws})
            conn.execute(text(
                "INSERT INTO wd_claims (id, thesis_id, text, kind, expected_effect, sort_order, "
                "created_at, workspace_id) VALUES (1, 1, 'spreads widen', 'claim', 'up', 1, "
                "'2026-01-01 00:00:00', :ws)"), {"ws": ws})
            conn.execute(text(
                "INSERT INTO wd_evidence (id, thesis_id, claim_id, source_type, title, body, "
                "stance, created_at, workspace_id) VALUES (1, 1, 1, 'note', 'note', 'body', "
                "'supports', '2026-01-01 00:00:00', :ws)"), {"ws": ws})
            conn.execute(text(
                "INSERT INTO wd_series_links (id, thesis_id, claim_id, series_id, role, "
                "created_at, workspace_id) VALUES (1, 1, 1, 1, 'driver', "
                "'2026-01-01 00:00:00', :ws)"), {"ws": ws})
            conn.execute(text(
                "INSERT INTO wd_related_theses (id, from_thesis_id, to_thesis_id, role, note, "
                "created_at, workspace_id) VALUES (1, 1, 2, 'related', 'n', "
                "'2026-01-01 00:00:00', :ws)"), {"ws": ws})
            conn.execute(text(
                "INSERT INTO notifications (id, user_id, kind, title, body, url, created_at, "
                "workspace_id) VALUES (1, 1, 'alert', 'Hello', 'body', '/alerts/', "
                "'2026-01-01 00:00:00', :ws)"), {"ws": ws})
        yield app
        db.session.remove()


def _snapshot():
    q = {
        "wd_theses": "SELECT id, title, workspace_id FROM wd_theses",
        "wd_claims": "SELECT id, thesis_id, text FROM wd_claims",
        "wd_evidence": "SELECT id, thesis_id, claim_id, title FROM wd_evidence",
        "wd_series_links": "SELECT id, thesis_id, series_id, role FROM wd_series_links",
        "wd_related_theses": "SELECT id, from_thesis_id, to_thesis_id, role FROM wd_related_theses",
        "notifications": "SELECT id, user_id, title, url FROM notifications",
    }
    return {t: sorted(tuple(r) for r in db.session.execute(text(sql))) for t, sql in q.items()}


def _columns(table):
    return {c["name"] for c in inspect(db.engine).get_columns(table)}


def _tables():
    return set(inspect(db.engine).get_table_names())


def _fk_ok():
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1


def test_0035_down_and_up_keeps_thesis_children_and_inbox(app_at_prev):
    before = _snapshot()
    assert all(before[t] for t in before), before
    assert "signal" not in _columns("wd_theses")
    assert "subject_event_id" not in _columns("notifications")
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert "signal" in _columns("wd_theses")
    assert "subject_event_id" in _columns("notifications")
    assert "emailed_at" in _columns("notifications")
    assert {"subject_alert_rules", "subject_alert_events"} <= _tables()
    assert _snapshot() == before
    signals = list(db.session.execute(text("SELECT id, signal FROM wd_theses ORDER BY id")))
    assert signals == [(1, None), (2, None)]
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    assert "signal" not in _columns("wd_theses")
    assert "subject_event_id" not in _columns("notifications")
    assert "emailed_at" not in _columns("notifications")
    assert "subject_alert_rules" not in _tables()
    assert _snapshot() == before
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert "signal" in _columns("wd_theses")
    assert _snapshot() == before
    _fk_ok()
