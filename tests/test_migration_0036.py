"""Migration 0036_user_settings (PR #13, was 0031): additive user columns, child rows survive up and down."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0035_subject_alerts_signal"
HEAD = "0036_user_settings"
NEW_COLS = {"timezone", "hidden_apps", "auth_rev"}


@pytest.fixture()
def app_at_prev(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'users.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def test_0036_up_down_up_keeps_membership(app_at_prev):
    assert not NEW_COLS & {c["name"] for c in inspect(db.engine).get_columns("users")}
    ws = db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()
    db.session.execute(text(
        "INSERT INTO users (email, name, password_hash, role, active, created_at) "
        "VALUES ('mig@test.local', 'Mig', 'hash', 'owner', 1, CURRENT_TIMESTAMP)"))
    uid = db.session.execute(text("SELECT id FROM users WHERE email = 'mig@test.local'")).scalar()
    db.session.execute(text(
        "INSERT INTO memberships (user_id, workspace_id, role, created_at) "
        "VALUES (:uid, :ws, 'owner', CURRENT_TIMESTAMP)"), {"uid": uid, "ws": ws})
    db.session.commit()
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    cols = {c["name"] for c in inspect(db.engine).get_columns("users")}
    assert NEW_COLS <= cols
    row = db.session.execute(text(
        "SELECT timezone, hidden_apps, auth_rev FROM users WHERE id = :uid"), {"uid": uid}).one()
    assert row == (None, None, 0)
    assert db.session.execute(text(
        "SELECT role FROM memberships WHERE user_id = :uid"), {"uid": uid}).scalar() == "owner"
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    assert not NEW_COLS & {c["name"] for c in inspect(db.engine).get_columns("users")}
    assert db.session.execute(text(
        "SELECT email FROM users WHERE id = :uid"), {"uid": uid}).scalar() == "mig@test.local"
    assert db.session.execute(text(
        "SELECT role FROM memberships WHERE user_id = :uid"), {"uid": uid}).scalar() == "owner"
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert db.session.execute(text("SELECT version_num FROM alembic_version")).scalar() == HEAD
    assert db.session.execute(text(
        "SELECT role FROM memberships WHERE user_id = :uid"), {"uid": uid}).scalar() == "owner"
