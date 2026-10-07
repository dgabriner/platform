"""P0.5 follow-ups: safe Postgres conninfo, quoted OWNER, stale hello_test_* cleanup.

P0.6: overlapping runs never FORCE-drop each other, and teardown never fails a green run."""
import os
import uuid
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
    # Unique per run, so two runs never create the same leftover name (P0.14).
    stale = f"hello_test_{dead_pid}_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(maint, autocommit=True) as conn:
        cf._drop_db(conn, stale)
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
            cf._drop_db(conn, stale)


def _maint_or_skip():
    if not os.environ.get("TEST_DATABASE_URL", "").startswith("postgres"):
        pytest.skip("Postgres only")
    return cf._ISOLATED_PG.get("maint_conninfo") or cf._conninfo(os.environ["TEST_DATABASE_URL"], "postgres")


def test_cleanup_skips_stale_named_db_that_is_still_in_use():
    """P0.6: a run whose pid we cannot see but whose DB is connected is left alone, no error."""
    import psycopg
    maint = _maint_or_skip()
    dead_pid = 1_999_999_998
    assert not cf._pid_alive(dead_pid)
    busy = f"hello_test_{dead_pid}_0b5e55ed_test"
    base = os.environ["TEST_DATABASE_URL"]
    with psycopg.connect(maint, autocommit=True) as conn:
        cf._drop_db(conn, busy)
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(
            sql.Identifier(busy), sql.Identifier("hello")))
    other_run = psycopg.connect(cf._conninfo(base, busy), autocommit=True)
    try:
        cf._cleanup_stale_test_databases(maint)
        assert other_run.execute("SELECT 1").fetchone() == (1,)  # not terminated
        with psycopg.connect(maint, autocommit=True) as conn:
            assert conn.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (busy,)).fetchone() == (1,)
    finally:
        other_run.close()
        with psycopg.connect(maint, autocommit=True) as conn:
            assert cf._drop_db(conn, busy) is True


def test_own_session_db_is_guarded_against_other_runs():
    """P0.6: our isolated DB has a guard connection, so a plain DROP from elsewhere fails."""
    import psycopg
    maint = _maint_or_skip()
    name = cf._ISOLATED_PG.get("db_name")
    if not name:
        pytest.skip("not an isolated Postgres session")
    assert cf._ISOLATED_PG.get("guard") is not None
    with psycopg.connect(maint, autocommit=True) as conn:
        assert cf._drop_db(conn, name, attempts=1) is False
        assert conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone() == (1,)


def test_drop_db_never_uses_force():
    """P0.6: FORCE fails when any backend on the DB is not ours (autovacuum, another run)."""
    import inspect
    assert "FORCE" not in inspect.getsource(cf._drop_db).split('"""')[-1]


def test_teardown_error_does_not_fail_the_session(monkeypatch, capsys):
    """P0.6: the exact flake (permission denied to terminate process) is reported, not raised."""
    import psycopg

    def boom(*_a, **_k):
        raise psycopg.errors.InsufficientPrivilege("permission denied to terminate process")

    monkeypatch.setitem(cf._ISOLATED_PG, "db_name", "hello_test_1_feedface_test")
    monkeypatch.setitem(cf._ISOLATED_PG, "maint_conninfo", "dbname=postgres")
    monkeypatch.setitem(cf._ISOLATED_PG, "guard", None)
    # The session's real lock must survive: _drop_isolated_postgres releases whatever is here.
    session_lock = cf._ISOLATED_PG.get("lock")
    monkeypatch.setitem(cf._ISOLATED_PG, "lock", None)
    monkeypatch.setenv("TEST_DATABASE_URL_ISOLATED", os.environ.get("TEST_DATABASE_URL_ISOLATED", "x"))
    monkeypatch.setattr(psycopg, "connect", boom)
    cf._drop_isolated_postgres()  # must not raise
    assert "cleanup skipped: InsufficientPrivilege" in capsys.readouterr().out
    if session_lock is not None:   # Postgres pass: the shared lock is still ours
        assert cf._pg_test_lock_is_ours(session_lock)


def test_teardown_test_leaves_a_held_lock_alone(monkeypatch, capsys, tmp_path):
    """Regression for the early release: run the teardown test above with a stand-in session
    lock (works on SQLite too) and check the kernel still sees it held by this pid."""
    path = str(tmp_path / "session.lock")
    fake_session_lock = cf._acquire_pg_test_lock(path, timeout=1)
    try:
        monkeypatch.setattr(cf, "PG_TEST_LOCK", path)
        monkeypatch.setitem(cf._ISOLATED_PG, "lock", fake_session_lock)
        with pytest.MonkeyPatch.context() as inner:
            test_teardown_error_does_not_fail_the_session(inner, capsys)
        assert cf._ISOLATED_PG["lock"] is fake_session_lock
        assert cf._pg_test_lock_is_ours(fake_session_lock, path)
    finally:
        if not fake_session_lock.closed:   # with the bug it was already closed by teardown
            cf._release_pg_test_lock(fake_session_lock)
    assert not cf._pg_test_lock_is_ours(fake_session_lock, path)   # the probe can tell
