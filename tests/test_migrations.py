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
