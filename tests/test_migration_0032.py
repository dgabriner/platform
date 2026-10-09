"""Migrations 0032 and 0033 add columns with batch mode.

On SQLite, batch mode rebuilds the table. These tests seed a parent and a child,
run the migration down and up through env.py, and check the child row keeps its link.
"""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0031_meal_c8_foods_plan_shop"
MID = "0032_pb_areas_priority"
HEAD = "0033_re_drive_minutes"


@pytest.fixture()
def app_at_0031(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'daily.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def _ws():
    return db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()


def _fk_ok():
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []


def test_0032_keeps_tasks_and_adds_priority(app_at_0031):
    ws = _ws()
    db.session.execute(text(
        "INSERT INTO pb_projects (workspace_id, name, status, created_at) "
        "VALUES (:ws, 'MIG project (fake)', 'active', CURRENT_TIMESTAMP)"), {"ws": ws})
    pid = db.session.execute(text("SELECT id FROM pb_projects")).scalar()
    db.session.execute(text(
        "INSERT INTO pb_tasks (workspace_id, project_id, title, status, created_at) "
        "VALUES (:ws, :pid, 'MIG task (fake)', 'todo', CURRENT_TIMESTAMP)"),
        {"ws": ws, "pid": pid})
    db.session.commit()
    db.session.remove()

    flask_migrate.upgrade(revision=MID)
    cols = {c["name"] for c in inspect(db.engine).get_columns("pb_projects")}
    task_cols = {c["name"] for c in inspect(db.engine).get_columns("pb_tasks")}
    assert "area" in cols and "priority" in task_cols
    row = db.session.execute(text(
        "SELECT project_id, title, priority FROM pb_tasks")).one()
    assert row == (pid, "MIG task (fake)", "normal")
    _fk_ok()
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    assert "area" not in {c["name"] for c in inspect(db.engine).get_columns("pb_projects")}
    assert db.session.execute(text("SELECT project_id, title FROM pb_tasks")).one() == (
        pid, "MIG task (fake)")
    _fk_ok()
    db.session.remove()

    flask_migrate.upgrade(revision=MID)
    assert db.session.execute(text("SELECT project_id FROM pb_tasks")).scalar() == pid


def test_0033_keeps_change_rows_and_adds_drive_minutes(app_at_0031):
    flask_migrate.upgrade(revision=MID)
    ws = _ws()
    db.session.execute(text(
        "INSERT INTO re_properties (workspace_id, name, status, created_at) "
        "VALUES (:ws, 'MIG parcel (fake)', 'watching', CURRENT_TIMESTAMP)"), {"ws": ws})
    pid = db.session.execute(text("SELECT id FROM re_properties")).scalar()
    db.session.execute(text(
        "INSERT INTO re_changes (workspace_id, property_id, kind, source, observed_on, alert, created_at) "
        "VALUES (:ws, :pid, 'created', 'app', '2026-10-09', 0, CURRENT_TIMESTAMP)"),
        {"ws": ws, "pid": pid})
    db.session.commit()
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert "drive_minutes" in {c["name"] for c in inspect(db.engine).get_columns("re_properties")}
    assert db.session.execute(text("SELECT property_id, kind FROM re_changes")).one() == (pid, "created")
    assert db.session.execute(text("SELECT drive_minutes FROM re_properties")).scalar() is None
    _fk_ok()
    db.session.remove()

    flask_migrate.downgrade(revision=MID)
    assert "drive_minutes" not in {c["name"] for c in inspect(db.engine).get_columns("re_properties")}
    assert db.session.execute(text("SELECT property_id FROM re_changes")).scalar() == pid
    _fk_ok()
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert db.session.execute(text("SELECT version_num FROM alembic_version")).scalar() == HEAD
    assert db.session.execute(text("SELECT property_id FROM re_changes")).scalar() == pid
