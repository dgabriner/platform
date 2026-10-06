"""Run the real Alembic migrations (not create_all) against throwaway SQLite files."""
import sqlite3

import flask_migrate
import pytest
from sqlalchemy import inspect

from platform_app import create_app
from platform_app.core.extensions import db


@pytest.fixture()
def file_app(tmp_path):
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": url})
    app.db_path = tmp_path / "mig.db"
    return app


def test_upgrade_fresh_db_seeds_and_matches_models(file_app):
    with file_app.app_context():
        flask_migrate.upgrade()
        tables = set(inspect(db.engine).get_table_names())
        assert {"greetings", "counters", "users", "alembic_version"} <= tables
        from platform_app.apps.demo.models import Greeting
        assert db.session.execute(db.select(Greeting)).scalar().message == "Hello, world!"
        # models and migrations agree (equivalent of `flask db check`)
        from alembic.autogenerate import compare_metadata
        from alembic.migration import MigrationContext
        with db.engine.connect() as conn:
            ctx = MigrationContext.configure(conn, opts={"compare_type": True})
            assert compare_metadata(ctx, db.metadata) == []
        flask_migrate.downgrade(revision="base")
        assert set(inspect(db.engine).get_table_names()) <= {"alembic_version"}


def test_upgrade_legacy_hello_db_preserves_data(file_app):
    con = sqlite3.connect(file_app.db_path)
    con.executescript("""
        CREATE TABLE greetings (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                                message TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE counters (key TEXT PRIMARY KEY, value INTEGER NOT NULL DEFAULT 0);
        INSERT INTO greetings (name, message, created_at) VALUES ('World', 'Hello, world!', '2026-10-05 21:56:35');
        INSERT INTO greetings (name, message, created_at) VALUES ('Daniel', 'Fresh bread', '2026-10-05 21:56:47');
        INSERT INTO counters VALUES ('visits', 7);
    """)
    con.commit()
    con.close()
    with file_app.app_context():
        flask_migrate.upgrade()
        from platform_app.apps.demo.models import Greeting
        from platform_app.core.models import Counter
        rows = db.session.execute(db.select(Greeting).order_by(Greeting.id)).scalars().all()
        assert [r.message for r in rows] == ["Hello, world!", "Fresh bread"]
        assert rows[1].created_at.isoformat() == "2026-10-05T21:56:47"
        assert Counter.get_value("visits") == 7


def test_upgrade_maps_legacy_roles_to_default_workspace(file_app):
    """A database at 0006 (before workspaces; global users.role) gains a default workspace with every user in it."""
    from sqlalchemy import text
    with file_app.app_context():
        flask_migrate.upgrade(revision="0006_fix_greetings_seq")
        db.session.execute(text("""
            INSERT INTO users (id, email, name, password_hash, role, active, created_at) VALUES
              (1, 'own@x.local', 'Own', 'h', 'owner', 1, '2026-10-01 10:00:00'),
              (2, 'stf@x.local', 'Stf', 'h', 'staff', 1, '2026-10-01 10:00:00'),
              (3, 'drv@x.local', 'Drv', 'h', 'driver', 1, '2026-10-01 10:00:00'),
              (4, 'odd@x.local', 'Odd', 'h', 'baker', 0, '2026-10-01 10:00:00')"""))
        db.session.execute(text("INSERT INTO greetings (name, message, created_at, author_id) "
                                "VALUES ('Own', 'legacy row', '2026-10-01 10:00:00', 1)"))
        db.session.execute(text("INSERT INTO products (name, price, in_stock, created_at) "
                                "VALUES ('Rye', 4.5, 1, '2026-10-01 10:00:00')"))
        db.session.commit()

        flask_migrate.upgrade()
        from platform_app.apps.demo.models import Greeting, Product
        from platform_app.core.models import Membership, User, Workspace
        workspaces = db.session.execute(db.select(Workspace)).scalars().all()
        assert [w.slug for w in workspaces] == ["default"]
        ws = workspaces[0]
        roles = {m.user.email: m.role for m in db.session.execute(
            db.select(Membership).filter_by(workspace_id=ws.id)).scalars()}
        assert roles == {"own@x.local": "owner", "stf@x.local": "member", "drv@x.local": "viewer",
                         "odd@x.local": "viewer"}  # unknown legacy role: least privilege
        # stage 1 keeps the legacy column untouched
        assert {u.email: u.role for u in db.session.execute(db.select(User)).scalars()}["stf@x.local"] == "staff"
        greetings = db.session.execute(db.select(Greeting).order_by(Greeting.id)).scalars().all()
        assert [g.message for g in greetings][-1] == "legacy row"  # 0001 also seeds "Hello, world!"
        assert {g.workspace_id for g in greetings} == {ws.id}
        assert [p.workspace_id for p in db.session.execute(db.select(Product)).scalars()] == [ws.id]
        owner = db.session.get(User, 1)
        assert owner.is_platform_owner and owner.has_role("owner")
        assert not db.session.get(User, 2).is_platform_owner
        cols = {c["name"]: c for c in inspect(db.engine).get_columns("greetings")}
        assert cols["workspace_id"]["nullable"] is False
        db.session.remove()

        # downgrade back to 0006: workspace data goes, legacy roles and rows stay
        flask_migrate.downgrade(revision="0006_fix_greetings_seq")
        assert "memberships" not in inspect(db.engine).get_table_names()
        assert db.session.execute(text("SELECT role FROM users WHERE id = 2")).scalar() == "staff"
        assert db.session.execute(text("SELECT count(*) FROM greetings")).scalar() == len(greetings)


def test_legacy_hello_db_greetings_land_in_default_workspace(file_app):
    con = sqlite3.connect(file_app.db_path)
    con.executescript("""
        CREATE TABLE greetings (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                                message TEXT NOT NULL, created_at TEXT NOT NULL);
        INSERT INTO greetings (name, message, created_at) VALUES ('World', 'Hello, world!', '2026-10-05 21:56:35');
    """)
    con.commit()
    con.close()
    with file_app.app_context():
        flask_migrate.upgrade()
        from platform_app.apps.demo.models import Greeting
        from platform_app.core.models import Workspace
        ws = db.session.execute(db.select(Workspace).filter_by(slug="default")).scalar_one()
        assert {g.workspace_id for g in db.session.execute(db.select(Greeting)).scalars()} == {ws.id}
