import os

import pytest
from flask import g
from flask.testing import FlaskClient

from platform_app import create_app
from platform_app.core.extensions import db as _db
from platform_app.core.models import User, Workspace
from platform_app.core.workspaces import ensure_default_workspace, set_membership


def pytest_sessionstart(session):
    """When REQUIRE_DB_ENGINE is set (make test-pg sets it to postgresql), refuse to run
    unless the test database really uses that engine. Stops a SQLite run passing as Postgres."""
    want = os.environ.get("REQUIRE_DB_ENGINE")
    if not want:
        return
    app = create_app("testing")
    with app.app_context():
        got = _db.engine.dialect.name
    if got != want:
        pytest.exit(f"REQUIRE_DB_ENGINE={want} but the test database engine is {got}. "
                    "Check ENV_FILE / TEST_DATABASE_URL.", returncode=3)
    print(f"Test database engine verified: {got}")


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
