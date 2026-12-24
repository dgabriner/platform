"""Migration 0046 adds project and task columns with batch mode.

On SQLite, batch mode rebuilds the table. Seed a parent project and child task,
run down and up through env.py, and check the child keeps its link.
"""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0045_pb_assignments"
HEAD = "0046_pb_os_links"


@pytest.fixture()
def app_at_0045(tmp_path):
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


def test_0046_keeps_tasks_and_adds_os_columns(app_at_0045):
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
    assert "kind" not in {c["name"] for c in inspect(db.engine).get_columns("pb_projects")}
    assert db.session.execute(text("SELECT project_id, title FROM pb_tasks")).one() == (
        pid, "MIG task (fake)")
    _fk_ok()
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert db.session.execute(text("SELECT project_id FROM pb_tasks")).scalar() == pid
