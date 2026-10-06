"""P0.5 follow-ups: safe Postgres conninfo, quoted OWNER, stale hello_test_* cleanup."""
import os
from urllib.parse import unquote_plus

import pytest
from psycopg import sql

import conftest as cf


def test_conninfo_handles_special_chars_in_password():
    url = "postgresql://hello:p%40ss%3Dword@127.0.0.1:5432/hello_test"
    info = cf._conninfo(url, "postgres")
    # make_conninfo produces a parseable string; password is not spliced raw
    assert "host=127.0.0.1" in info
    assert "dbname=postgres" in info
    assert "user=hello" in info
    assert "p@ss=word" in unquote_plus(info) or "p@ss=word" in info


def test_create_database_sql_quotes_owner_identifier():
    # Mirror the CREATE DATABASE composition used in conftest
    stmt = sql.SQL("CREATE DATABASE {} OWNER {}").format(
        sql.Identifier("hello_test_1_abcd1234_test"), sql.Identifier("hello-role"))
    # AsString needs a connection in some versions; check bytes via as_string(None) fallback
    rendered = stmt.as_string(None)
    assert '"hello_test_1_abcd1234_test"' in rendered
    assert '"hello-role"' in rendered
    assert "OWNER hello-role" not in rendered  # must be quoted, not bare


def test_pid_alive_false_for_missing_process():
    assert cf._pid_alive(2_000_000_000) is False
    assert cf._pid_alive(os.getpid()) is True


def test_cleanup_drops_stale_hello_test_db():
    """Create a fake leftover DB named with a dead pid and ensure cleanup drops it."""
    if not os.environ.get("TEST_DATABASE_URL", "").startswith("postgres"):
        # On SQLite runs, still exercise helpers above; skip the live DROP.
        pytest.skip("Postgres only")
    import psycopg
    base = os.environ["TEST_DATABASE_URL"]
    # Prefer the maint URL from the session if present, else rebuild from env base before isolation
    maint = cf._ISOLATED_PG.get("maint_conninfo")
    if not maint:
        # Session already swapped TEST_DATABASE_URL to the isolated DB; use that host/user
        maint = cf._conninfo(base, "postgres")
    dead_pid = 1_999_999_999
    assert not cf._pid_alive(dead_pid)
    stale = f"hello_test_{dead_pid}_deadbeef_test"
    with psycopg.connect(maint, autocommit=True) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(stale)))
        owner = "hello"
        conn.execute(
            sql.SQL("CREATE DATABASE {} OWNER {}").format(
                sql.Identifier(stale), sql.Identifier(owner)))
    try:
        dropped = cf._cleanup_stale_test_databases(maint)
        assert dropped >= 1
        with psycopg.connect(maint, autocommit=True) as conn:
            exists = conn.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (stale,)).fetchone()
        assert exists is None
    finally:
        with psycopg.connect(maint, autocommit=True) as conn:
            conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(stale)))
