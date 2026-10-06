"""Migrations 0022 (connector_rate_limits) and 0023 (connector_http_cache) only create new
tables; neither rebuilds an existing one (0023's batch block only adds indexes to its own new
table). This runs both down to 0021_p27_followups and up again through the real
migrations/env.py on a seeded SQLite file and checks every existing row and link survives,
including connector_budgets, and that foreign keys stay ON."""
from datetime import date, datetime

import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0021_p27_followups"
NEW_TABLES = {"connector_rate_limits", "connector_http_cache"}


@pytest.fixture()
def seeded_app(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'p27js.db'}"})
    with app.app_context():
        flask_migrate.upgrade()
        from platform_app.core.models import (
            ConnectorBudget, ConnectorRateLimit, HttpCacheEntry, IngestRun, Observation, Series,
        )
        s = Series(source="fred", external_id="DGS10", title="10y")
        db.session.add(s)
        db.session.flush()
        db.session.add_all([
            Observation(series_id=s.id, date=date(2026, 1, 2), value=4.1, fetched_at=datetime(2026, 1, 3)),
            IngestRun(connector="fred", series_id=s.id, series_key=s.key, status="ok"),
            ConnectorBudget(connector="fred", day=date(2026, 1, 3), requests=3),
            ConnectorRateLimit(connector="fred", calls=[1.0, 2.0]),
            HttpCacheEntry(connector="fred", cache_key="k" * 64, url="u", body=b"{}",
                           expires_at=datetime(2026, 1, 4)),
        ])
        db.session.commit()
        db.session.remove()
        yield app
        db.session.remove()


def _snapshot():
    q = {
        "series": "SELECT id, source, external_id FROM series",
        "observations": "SELECT id, series_id, date, value, fetched_at FROM observations",
        "ingest_runs": "SELECT id, series_id, status FROM ingest_runs",
        "connector_budgets": "SELECT connector, day, requests FROM connector_budgets",
    }
    return {t: sorted(tuple(r) for r in db.session.execute(text(sql))) for t, sql in q.items()}


def test_0022_0023_down_and_up_keep_existing_rows(seeded_app):
    before = _snapshot()
    assert all(before.values())
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    assert not NEW_TABLES & set(inspect(db.engine).get_table_names())
    assert _snapshot() == before
    db.session.remove()

    flask_migrate.upgrade()
    assert NEW_TABLES <= set(inspect(db.engine).get_table_names())
    assert {i["name"] for i in inspect(db.engine).get_indexes("connector_http_cache")} == {
        "ix_connector_http_cache_connector", "ix_connector_http_cache_expires_at"}
    assert "total_calls" not in {c["name"] for c in inspect(db.engine).get_columns("connector_rate_limits")}
    assert _snapshot() == before
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
