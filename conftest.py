import os
import re
import uuid
from datetime import date
from urllib.parse import urlparse, urlunparse

import pytest
from flask import g
from flask.testing import FlaskClient

from platform_app import create_app, BASE_DIR
from platform_app.core.config import normalize_db_url
from platform_app.core.extensions import db as _db
from platform_app.core.models import User, Workspace
from platform_app.core.workspaces import ensure_default_workspace, set_membership

# Populated by pytest_sessionstart when isolating Postgres; cleaned in sessionfinish.
_ISOLATED_PG = {"db_name": None, "maint_conninfo": None, "guard": None, "lock": None}


def _load_env_files():
    """Match create_app dotenv order so we see the same TEST_DATABASE_URL."""
    from dotenv import load_dotenv

    load_dotenv(os.path.join(BASE_DIR, ".env"), override=False)
    env_file = os.environ.get("ENV_FILE")
    if env_file:
        path = env_file if os.path.isabs(env_file) else os.path.join(BASE_DIR, env_file)
        load_dotenv(path, override=True)


def _swap_db_name(url: str, name: str) -> str:
    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://", 1))
    return urlunparse(parsed._replace(path=f"/{name}"))


def _conninfo(url: str, dbname: str) -> str:
    """Build a libpq conninfo string safely (password may contain special characters)."""
    from psycopg.conninfo import make_conninfo
    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://", 1))
    return make_conninfo(
        host=parsed.hostname or "127.0.0.1",
        port=parsed.port or 5432,
        user=parsed.username,
        password=parsed.password or "",
        dbname=dbname,
    )


_HELLO_TEST_DB_RE = re.compile(r"^hello_test_(\d+)_([0-9a-f]+)_test$")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists but we cannot signal it
    return True


def _terminate_own_backends(conn, name: str) -> None:
    """End leftover connections to `name` that belong to our own role (pooled engines)."""
    conn.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        "WHERE datname = %s AND pid <> pg_backend_pid() AND usename = current_user",
        (name,),
    )


def _drop_db(conn, name: str, *, attempts: int = 5) -> bool:
    """Drop `name` without FORCE. Return True if it is gone, False if it is still in use.

    No WITH (FORCE): FORCE has to terminate every backend on the database and fails with
    "permission denied to terminate process" when one of them is not ours, such as an
    autovacuum worker or another run (P0.6). Plain DROP DATABASE asks autovacuum to exit by
    itself, and if a live run is connected it fails with ObjectInUse, which we treat as
    "not ours to drop" instead of killing that run.
    """
    import time

    import psycopg
    from psycopg import sql
    stmt = sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(name))
    for i in range(attempts):
        try:
            conn.execute(stmt)
            return True
        except psycopg.errors.ObjectInUse:
            if i == attempts - 1:
                return False
            time.sleep(0.5 * (i + 1))
    return False


def _cleanup_stale_test_databases(maint: str) -> int:
    """Drop leftover hello_test_<pid>_<id>_test DBs whose creating pid is gone.

    A database another run is still using (its guard connection is open) is skipped, and
    one that fails to drop for any reason is left for a later run, never a failure here.
    """
    import psycopg
    dropped = 0
    with psycopg.connect(maint, autocommit=True) as conn:
        rows = conn.execute(
            "SELECT datname FROM pg_database WHERE datname LIKE %s",
            ("hello_test_%_test",),
        ).fetchall()
        for (name,) in rows:
            m = _HELLO_TEST_DB_RE.match(name)
            if not m:
                continue
            if name == _ISOLATED_PG.get("db_name"):
                continue
            if _pid_alive(int(m.group(1))):
                continue
            try:
                gone = _drop_db(conn, name, attempts=1)
            except psycopg.Error as exc:
                print(f"Left stale Postgres test database {name}: {exc.__class__.__name__}")
                continue
            if gone:
                dropped += 1
                print(f"Dropped stale Postgres test database: {name}")
    return dropped


# One Postgres pytest pass at a time on the shared box (P0.14). Several passes at once used
# up the server's 100 connection slots and every run went red. The lock is a flock on one
# file in /tmp, so it covers `make check`, the handbook and plain `pytest` alike, and the
# kernel releases it when the process exits, even if it is killed.
PG_TEST_LOCK = os.environ.get("HELLO_PG_TEST_LOCK", "/tmp/hello-db-test-pg.lock")
PG_TEST_LOCK_TIMEOUT = float(os.environ.get("HELLO_PG_TEST_LOCK_TIMEOUT", "2700"))


def _acquire_pg_test_lock(path: str = PG_TEST_LOCK, timeout: float = PG_TEST_LOCK_TIMEOUT):
    """Wait for the shared Postgres test lock and return its open file (keep it open).

    Raises TimeoutError naming the holder's pid if it is not free within `timeout` seconds.
    """
    import fcntl
    import time

    fh = open(path, "a+")
    deadline = time.monotonic() + timeout
    announced = False
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            fh.seek(0)
            holder = fh.read().strip() or "unknown"
            if time.monotonic() >= deadline:
                fh.close()
                raise TimeoutError(f"Postgres test lock {path} still held by pid {holder} "
                                   f"after {timeout:.0f}s")
            if not announced:
                print(f"Waiting for the Postgres test lock {path} (held by pid {holder})...",
                      flush=True)
                announced = True
            time.sleep(min(2.0, max(0.05, deadline - time.monotonic())))
    fh.seek(0)
    fh.truncate()
    fh.write(str(os.getpid()))
    fh.flush()
    return fh


def _release_pg_test_lock(fh) -> None:
    import fcntl

    if fh is None:
        return
    try:
        fh.seek(0)
        fh.truncate()
        fcntl.flock(fh, fcntl.LOCK_UN)
    finally:
        fh.close()


def _pg_test_lock_is_ours(fh, path: str | None = None) -> bool:
    """True when `fh` (the session's lock file) is still open and this pid holds the flock.

    The probe opens a second descriptor and asks for the lock without waiting: a flock held on
    another open file blocks it even in this process. If the probe gets it, nobody held it, and
    it gives it straight back."""
    import fcntl

    if fh is None or fh.closed:
        return False
    with open(path or PG_TEST_LOCK, "a+") as probe:
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            probe.seek(0)
            return probe.read().strip() == str(os.getpid())
        fcntl.flock(probe, fcntl.LOCK_UN)
        return False


def _provision_isolated_postgres():
    """Give this pytest process its own Postgres database ending in `_test`.

    Stops parallel agents from sharing hello_test and breaking each other's drop_all.
    The `hello` role needs CREATEDB (see README).
    """
    _load_env_files()
    base = os.environ.get("TEST_DATABASE_URL", "")
    if not base.startswith("postgres"):
        return
    import psycopg
    from psycopg import sql

    try:
        _ISOLATED_PG["lock"] = _acquire_pg_test_lock()
    except TimeoutError as exc:
        pytest.exit(f"{exc}. Wait for that run to finish, or check that its pid is a real run.",
                    returncode=3)
    owner = urlparse(base.replace("postgresql+psycopg://", "postgresql://", 1)).username or "hello"
    db_name = f"hello_test_{os.getpid()}_{uuid.uuid4().hex[:8]}_test"
    isolated_url = normalize_db_url(_swap_db_name(base, db_name))
    maint = _conninfo(base, "postgres")
    _cleanup_stale_test_databases(maint)
    with psycopg.connect(maint, autocommit=True) as conn:
        conn.execute(
            sql.SQL("CREATE DATABASE {} OWNER {}").format(
                sql.Identifier(db_name), sql.Identifier(owner)))
    # Hold one idle connection to our database for the whole session, so another run's
    # stale cleanup sees it in use (plain DROP fails) even if it cannot see our pid.
    _ISOLATED_PG["guard"] = psycopg.connect(_conninfo(base, db_name), autocommit=True)
    os.environ["TEST_DATABASE_URL_ISOLATED"] = isolated_url
    # Keep TEST_DATABASE_URL pointing at the isolated DB too, for anything that
    # reads it after dotenv without going through create_app.
    os.environ["TEST_DATABASE_URL"] = isolated_url
    _ISOLATED_PG["db_name"] = db_name
    _ISOLATED_PG["maint_conninfo"] = maint
    print(f"Isolated Postgres test database: {db_name}")


def _drop_isolated_postgres():
    try:
        _drop_isolated_postgres_db()
    finally:
        _release_pg_test_lock(_ISOLATED_PG.get("lock"))
        _ISOLATED_PG["lock"] = None


def _drop_isolated_postgres_db():
    db_name = _ISOLATED_PG.get("db_name")
    maint = _ISOLATED_PG.get("maint_conninfo")
    if not db_name or not maint:
        return
    import psycopg

    guard = _ISOLATED_PG.get("guard")
    if guard is not None:
        guard.close()
        _ISOLATED_PG["guard"] = None
    try:
        with psycopg.connect(maint, autocommit=True) as conn:
            _terminate_own_backends(conn, db_name)
            if not _drop_db(conn, db_name):
                print(f"Could not drop {db_name} yet (still in use); a later run will clean it up.")
        _ISOLATED_PG["db_name"] = None
        _cleanup_stale_test_databases(maint)
    except psycopg.Error as exc:
        # Teardown must not turn a green run red; the stale sweep catches leftovers.
        print(f"Postgres test database cleanup skipped: {exc.__class__.__name__}: {exc}")
    finally:
        _ISOLATED_PG["db_name"] = None
        os.environ.pop("TEST_DATABASE_URL_ISOLATED", None)


def pytest_sessionstart(session):
    """Isolate Postgres, then verify REQUIRE_DB_ENGINE against the real dialect."""
    _provision_isolated_postgres()
    want = os.environ.get("REQUIRE_DB_ENGINE")
    if not want:
        return
    app = create_app("testing")
    with app.app_context():
        got = _db.engine.dialect.name
    if got != want:
        _drop_isolated_postgres()
        pytest.exit(f"REQUIRE_DB_ENGINE={want} but the test database engine is {got}. "
                    "Check ENV_FILE / TEST_DATABASE_URL.", returncode=3)
    print(f"Test database engine verified: {got}")


def pytest_sessionfinish(session, exitstatus):
    # A Postgres pass must hold the shared lock until here; a test that released it early let
    # another pass start alongside this one (the bug fixed in pg-lock-test-fix). Fail the run.
    if _ISOLATED_PG.get("db_name") and not _pg_test_lock_is_ours(_ISOLATED_PG.get("lock")):
        print(f"ERROR: the Postgres test lock {PG_TEST_LOCK} was released before the session "
              "ended; another pass could have run alongside this one.")
        if session.exitstatus == 0:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
    _drop_isolated_postgres()


class FreshUserClient(FlaskClient):
    """Tests hold an app context open, so Flask reuses `g` across requests; drop the cached
    flask-login user so every request authenticates from its own cookie/Bearer header."""

    def open(self, *args, **kwargs):
        g.pop("_login_user", None)
        return super().open(*args, **kwargs)


class _NoSMTP:
    """Stands in for smtplib.SMTP and SMTP_SSL in every test. Opening one is a test bug."""

    def __init__(self, *args, **kwargs):
        raise AssertionError("a test tried to open a real SMTP connection")


@pytest.fixture(autouse=True)
def _no_real_email(monkeypatch):
    """No test may ever send real email, whatever the config says (PR #12 review)."""
    import smtplib
    monkeypatch.setattr(smtplib, "SMTP", _NoSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _NoSMTP)


@pytest.fixture()
def app():
    app = create_app("testing")
    app.test_client_class = FreshUserClient
    with app.app_context():
        _db.create_all()
        ensure_default_workspace()  # what migration 0007 creates in a real database
        _db.session.commit()
        yield app
        _db.session.remove()
        _db.drop_all()


@pytest.fixture()
def db(app):
    return _db


@pytest.fixture()
def client(app):
    return app.test_client()


def _make_user(email, role, password="password123", name=None, workspace=None):
    """User with a membership: `role` (owner/admin/member/viewer, or legacy owner/staff/driver)
    in `workspace` (default: the default workspace). role=None creates no membership."""
    u = User(email=email, name=name or email.split("@")[0])
    u.set_password(password)
    _db.session.add(u)
    if role is not None:
        set_membership(u, workspace or ensure_default_workspace(), role)
    _db.session.commit()
    return u


def _make_workspace(slug, name=None):
    ws = Workspace(slug=slug, name=name or slug.replace("-", " ").title())
    _db.session.add(ws)
    _db.session.commit()
    return ws


@pytest.fixture()
def make_user(app):
    return _make_user


@pytest.fixture()
def make_workspace(app):
    return _make_workspace


# Workspace roles in the default workspace. `staff` and `driver` are the pre-workspace names
# kept as aliases (staff -> member, driver -> viewer), so older tests read the same.
@pytest.fixture()
def owner(app):
    return _make_user("owner@test.local", "owner")


@pytest.fixture()
def admin_user(app):
    return _make_user("admin@test.local", "admin")


@pytest.fixture()
def member(app):
    return _make_user("member@test.local", "member")


@pytest.fixture()
def viewer(app):
    return _make_user("viewer@test.local", "viewer")


@pytest.fixture()
def staff(member):
    return member


@pytest.fixture()
def driver(viewer):
    return viewer


@pytest.fixture()
def login(client):
    def _login(user, password="password123"):
        return client.post("/login", data={"email": user.email, "password": password})
    return _login


@pytest.fixture()
def today():
    """Today's date, read when each test starts. Never set TODAY = date.today() at module level:
    a run that crosses midnight keeps yesterday while app code and seeds read the new day."""
    return date.today()


@pytest.fixture()
def scoped_token(app):
    """scoped_token(scopes, ceiling="admin", workspace=None) -> Authorization header for a new
    service-account token with exactly those scopes (default: the default workspace)."""
    from platform_app.core.auth.tokens import create_service_account, issue_token
    made = []

    def _token(scopes, ceiling="admin", workspace=None):
        made.append(1)
        sa = create_service_account(f"test-bot-{len(made)}", workspace or ensure_default_workspace(), ceiling)
        _tok, plaintext = issue_token(scopes=scopes, service_account=sa)
        _db.session.commit()
        return {"Authorization": f"Bearer {plaintext}"}
    return _token


class BuiltApp:
    """A separate app built with its own ENABLED_APPS (see the app_with fixture)."""

    def __init__(self, app):
        self.app = app
        self.client = app.test_client()

    def user(self, email, role, workspace=None):
        return _make_user(email, role, workspace=workspace)

    def login(self, user, password="password123"):
        return self.client.post("/login", data={"email": user.email, "password": password})

    def token(self, user):
        t = user.issue_api_token()
        _db.session.commit()
        return {"Authorization": f"Bearer {t}"}


@pytest.fixture()
def app_with():
    """app_with("meals") -> BuiltApp for an app created with ENABLED_APPS="meals" (tables and
    the default workspace exist). Do not combine with the `app` fixture in one test."""
    ctxs = []

    def _build(enabled):
        a = create_app("testing", {"ENABLED_APPS": enabled})
        a.test_client_class = FreshUserClient
        ctx = a.app_context()
        ctx.push()
        _db.create_all()
        ensure_default_workspace()
        _db.session.commit()
        ctxs.append(ctx)
        return BuiltApp(a)

    yield _build
    # Postgres: end every app's session and pooled connections before dropping (see test_enabled_apps).
    apps = [c.app for c in ctxs]
    for ctx in reversed(ctxs):
        _db.session.remove()
        _db.engine.dispose()
        ctx.pop()
    for a in reversed(apps):
        with a.app_context():
            _db.drop_all()
            _db.session.remove()
            _db.engine.dispose()


@pytest.fixture()
def token_for(app):
    def _token(user):
        t = user.issue_api_token()
        _db.session.commit()
        return {"Authorization": f"Bearer {t}"}
    return _token
