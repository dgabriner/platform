"""After flask db upgrade on Postgres, inserting a greeting must not hit id=1 again."""
import os
import uuid
from urllib.parse import urlparse, urlunparse

import flask_migrate
import psycopg
import pytest
from sqlalchemy import text

from platform_app import create_app
from platform_app.core.config import normalize_db_url
from platform_app.core.extensions import db
from platform_app.apps.demo.models.greeting import Greeting


def _base_postgres_url() -> str | None:
    for key in ("TEST_DATABASE_URL", "DATABASE_URL"):
        url = os.environ.get(key)
        if url and url.startswith("postgres"):
            return url
    env_path = os.path.join(os.path.dirname(__file__), "..", ".env.postgres")
    if os.path.isfile(env_path):
        with open(env_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line.startswith("TEST_DATABASE_URL=") or line.startswith("DATABASE_URL="):
                    val = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if val.startswith("postgres"):
                        return val
    return None


def _swap_db_name(url: str, name: str) -> str:
    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://", 1))
    return urlunparse(parsed._replace(path=f"/{name}"))


def _conninfo(url: str, dbname: str) -> str:
    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://", 1))
    return (
        f"host={parsed.hostname} port={parsed.port or 5432} "
        f"user={parsed.username} password={parsed.password or ''} dbname={dbname}"
    )


@pytest.fixture()
def upgraded_postgres_app():
    base = _base_postgres_url()
    if not base:
        pytest.skip("Postgres URL required (TEST_DATABASE_URL or .env.postgres)")

    # Name must end in _test so TestingConfig's Postgres guard (P0.1) accepts it.
    db_name = f"hello_seqfix_{uuid.uuid4().hex[:8]}_test"
    target_url = normalize_db_url(_swap_db_name(base, db_name))
    maint = _conninfo(base, "postgres")

    owner = urlparse(base.replace("postgresql+psycopg://", "postgresql://", 1)).username or "hello"
    with psycopg.connect(maint, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{db_name}" OWNER {owner}')

    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": target_url})
    try:
        with app.app_context():
            flask_migrate.upgrade()
            yield app
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()
        import conftest as cf
        with psycopg.connect(maint, autocommit=True) as conn:
            cf._terminate_own_backends(conn, db_name)
            cf._drop_db(conn, db_name)


def test_insert_greeting_after_postgres_upgrade(upgraded_postgres_app):
    with upgraded_postgres_app.app_context():
        assert db.session.execute(text("SELECT COUNT(*) FROM greetings")).scalar() >= 1
        seq = db.session.execute(text(
            "SELECT c.relname FROM pg_class c "
            "JOIN pg_depend d ON d.objid = c.oid "
            "JOIN pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid "
            "WHERE c.relkind = 'S' AND a.attrelid = 'greetings'::regclass AND a.attname = 'id'"
        )).scalar()
        assert seq == "greetings_id_seq", f"unexpected sequence name {seq!r}"

        g = Greeting(name="AfterUpgrade", message="should get id 2+")
        db.session.add(g)
        db.session.commit()
        assert g.id >= 2
