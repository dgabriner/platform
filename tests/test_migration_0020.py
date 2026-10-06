"""Migration 0020 adds columns via Alembic batch mode, and its SQLite downgrade rebuilds
pb_projects and meal_recipes (copy, DROP, rename). Those are parents of pb_tasks and
meal_plan_entries (ondelete=CASCADE), so this checks a seeded database keeps every row
across 0020 down and up again (migrations/env.py runs SQLite migrations with FKs OFF)."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

TABLES = ("pb_projects", "pb_tasks", "meal_recipes", "meal_plan_entries")
NEW_COLS = {"pb_projects": "budget_spent", "pb_tasks": "hours_spent", "meal_recipes": "ingredients"}


@pytest.fixture()
def seeded_app(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'p25.db'}"})
    with app.app_context():
        flask_migrate.upgrade()
        result = app.test_cli_runner().invoke(args=["seed"])
        assert result.exit_code == 0, result.output
        db.session.remove()
        yield app
        db.session.remove()


def _snapshot():
    """Primary keys (and parent keys for children) per table, by raw SQL so it works at 0019."""
    q = {
        "pb_projects": "SELECT id FROM pb_projects",
        "pb_tasks": "SELECT id, project_id FROM pb_tasks",
        "meal_recipes": "SELECT id FROM meal_recipes",
        "meal_plan_entries": "SELECT id, recipe_id FROM meal_plan_entries",
    }
    return {t: sorted(tuple(r) for r in db.session.execute(text(sql))) for t, sql in q.items()}


def _columns(table):
    return {c["name"] for c in inspect(db.engine).get_columns(table)}


def test_0020_down_and_up_keeps_projects_tasks_and_meal_plan(seeded_app):
    before = _snapshot()
    assert all(before[t] for t in TABLES), before  # seed gave every table rows
    db.session.remove()

    flask_migrate.downgrade(revision="0019_app_ui_series")
    assert all(col not in _columns(t) for t, col in NEW_COLS.items())
    assert _snapshot() == before
    db.session.remove()

    flask_migrate.upgrade()
    assert all(col in _columns(t) for t, col in NEW_COLS.items())
    assert _snapshot() == before
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
