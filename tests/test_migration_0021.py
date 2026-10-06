"""Migration 0021 adds connector_budgets and observations.fetched_at. Its SQLite downgrade
rebuilds observations in batch mode (copy, DROP, rename). This seeds series, observations,
a schedule and ingest runs, runs 0021 down and up through the real migrations/env.py, and
checks every row and link survives and foreign keys stay ON."""
from datetime import date, datetime

import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0020_p25_first_feat"


@pytest.fixture()
def seeded_app(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'p27.db'}"})
    with app.app_context():
        flask_migrate.upgrade()
        from platform_app.core.models import ConnectorBudget, IngestRun, Observation, Series, SeriesSchedule
        a = Series(source="fred", external_id="DGS10", title="10y")
        b = Series(source="tiingo", external_id="SPY", title="SPY")
        db.session.add_all([a, b])
        db.session.flush()
        db.session.add_all([
            Observation(series_id=a.id, date=date(2026, 1, 2), value=4.1, fetched_at=datetime(2026, 1, 3)),
            Observation(series_id=a.id, date=date(2026, 1, 5), value=4.2),
            Observation(series_id=b.id, date=date(2026, 1, 2), value=500.0, fetched_at=datetime(2026, 1, 3)),
            SeriesSchedule(series_id=a.id, interval_seconds=3600),
            IngestRun(connector="fred", series_id=a.id, series_key=a.key, status="ok"),
            IngestRun(connector="tiingo", series_id=b.id, series_key=b.key, status="budget_exhausted"),
            ConnectorBudget(connector="tiingo", day=date(2026, 1, 3), requests=7),
        ])
        db.session.commit()
        db.session.remove()
        yield app
        db.session.remove()


def _snapshot():
    q = {
        "series": "SELECT id, source, external_id FROM series",
        "observations": "SELECT id, series_id, date, value FROM observations",
        "series_schedules": "SELECT id, series_id FROM series_schedules",
        "ingest_runs": "SELECT id, series_id, status FROM ingest_runs",
    }
    return {t: sorted(tuple(r) for r in db.session.execute(text(sql))) for t, sql in q.items()}


def _columns(table):
    return {c["name"] for c in inspect(db.engine).get_columns(table)}


def test_0021_down_and_up_keeps_series_observations_and_runs(seeded_app):
    before = _snapshot()
    assert len(before["observations"]) == 3 and len(before["ingest_runs"]) == 2
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    assert "fetched_at" not in _columns("observations")
    assert "connector_budgets" not in inspect(db.engine).get_table_names()
    assert _snapshot() == before
    db.session.remove()

    flask_migrate.upgrade()
    assert "fetched_at" in _columns("observations")
    assert "connector_budgets" in inspect(db.engine).get_table_names()
    assert _snapshot() == before
    # the stamp is not invented on the way back up
    assert db.session.execute(text("SELECT count(*) FROM observations WHERE fetched_at IS NOT NULL")).scalar() == 0
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
