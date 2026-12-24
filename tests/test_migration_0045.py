"""Migration 0045 adds project OS tables and columns with batch mode.

On SQLite, batch mode rebuilds the table. Seed a parent project and child task,
run down and up through env.py, and check the child keeps its link.
"""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0039_brk_brokerage"
HEAD = "0045_pb_os_links"
NEW_TABLES = (
    "pb_goals",
    "pb_milestones",
    "pb_checklist_items",
    "pb_cost_items",
    "pb_notes",
    "pb_assignments",
    "pb_task_deps",
)


@pytest.fixture()
def app_at_prev(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'os.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def _ws():
    return db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()


def _fk_ok():
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []


def test_0045_keeps_tasks_and_adds_os_columns(app_at_prev):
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

    flask_migrate.upgrade(revision=HEAD)
    tables = set(inspect(db.engine).get_table_names())
    assert set(NEW_TABLES) <= tables
    cols = {c["name"] for c in inspect(db.engine).get_columns("pb_projects")}
    task_cols = {c["name"] for c in inspect(db.engine).get_columns("pb_tasks")}
    assert "kind" in cols and "goal_id" in cols
    assert "parent_id" in task_cols and "source_ref" in task_cols
    row = db.session.execute(text(
        "SELECT project_id, title, recurrence FROM pb_tasks")).one()
    assert row == (pid, "MIG task (fake)", "none")
    _fk_ok()
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    tables = set(inspect(db.engine).get_table_names())
    assert set(NEW_TABLES).isdisjoint(tables)
    assert "kind" not in {c["name"] for c in inspect(db.engine).get_columns("pb_projects")}
    assert db.session.execute(text("SELECT project_id, title FROM pb_tasks")).one() == (
        pid, "MIG task (fake)")
    _fk_ok()
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert db.session.execute(text("SELECT project_id FROM pb_tasks")).scalar() == pid
