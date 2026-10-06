import os
import uuid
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
_ISOLATED_PG = {"db_name": None, "maint_conninfo": None}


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
    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://", 1))
    return (
        f"host={parsed.hostname} port={parsed.port or 5432} "
        f"user={parsed.username} password={parsed.password or ''} dbname={dbname}"
    )


def _provision_isolated_postgres():
    """Give this pytest process its own Postgres database ending in `_test`.

    Stops parallel agents from sharing hello_test and breaking each other's drop_all.
    """
    _load_env_files()
    base = os.environ.get("TEST_DATABASE_URL", "")
    if not base.startswith("postgres"):
        return
    import psycopg

    owner = urlparse(base.replace("postgresql+psycopg://", "postgresql://", 1)).username or "hello"
    db_name = f"hello_test_{os.getpid()}_{uuid.uuid4().hex[:8]}_test"
    isolated_url = normalize_db_url(_swap_db_name(base, db_name))
    maint = _conninfo(base, "postgres")
    with psycopg.connect(maint, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{db_name}" OWNER {owner}')
    os.environ["TEST_DATABASE_URL_ISOLATED"] = isolated_url
    # Keep TEST_DATABASE_URL pointing at the isolated DB too, for anything that
    # reads it after dotenv without going through create_app.
    os.environ["TEST_DATABASE_URL"] = isolated_url
    _ISOLATED_PG["db_name"] = db_name
    _ISOLATED_PG["maint_conninfo"] = maint
    print(f"Isolated Postgres test database: {db_name}")


def _drop_isolated_postgres():
    db_name = _ISOLATED_PG.get("db_name")
    maint = _ISOLATED_PG.get("maint_conninfo")
    if not db_name or not maint:
        return
    import psycopg

    try:
        with psycopg.connect(maint, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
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
    _drop_isolated_postgres()


class FreshUserClient(FlaskClient):
    """Tests hold an app context open, so Flask reuses `g` across requests; drop the cached
    flask-login user so every request authenticates from its own cookie/Bearer header."""

    def open(self, *args, **kwargs):
        g.pop("_login_user", None)
        return super().open(*args, **kwargs)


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
def token_for(app):
    def _token(user):
        t = user.issue_api_token()
        _db.session.commit()
        return {"Authorization": f"Bearer {t}"}
    return _token
