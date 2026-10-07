"""ENABLED_APPS: only enabled apps contribute pages, API, admin views, jobs, nav and hooks.

Models of every discovered app are always loaded, so the schema (and Alembic history) does not
depend on which apps are enabled.
"""
import os
import re
import subprocess
import sys
import textwrap

import pytest
from flask import g
from sqlalchemy import inspect

import platform_app.apps
from platform_app import create_app
from platform_app.core import registry
from platform_app.core.extensions import db as _db
from platform_app.core.jobs import NIGHTLY_CONTRIBUTORS, TASKS, enabled_tasks, enqueue, run_pending
from platform_app.core.models import Job, User

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Ctx:
    """A Flask app built with a given ENABLED_APPS, with tables created and helpers."""

    def __init__(self, enabled):
        self.app = create_app("testing", {"ENABLED_APPS": enabled})
        self.client = self.app.test_client()

    def get(self, *a, **kw):
        g.pop("_login_user", None)
        return self.client.get(*a, **kw)

    def post(self, *a, **kw):
        g.pop("_login_user", None)
        return self.client.post(*a, **kw)

    def user(self, email, role):
        from platform_app.core.workspaces import ensure_default_workspace, set_membership
        u = User(email=email, name=email.split("@")[0])
        u.set_password("password123")
        _db.session.add(u)
        set_membership(u, ensure_default_workspace(), role)
        _db.session.commit()
        return u

    def login(self, user):
        return self.post("/login", data={"email": user.email, "password": "password123"})

    def bearer(self, user):
        t = user.issue_api_token()
        _db.session.commit()
        return {"Authorization": f"Bearer {t}"}


@pytest.fixture()
def build():
    ctxs = []

    def _build(enabled):
        c = _Ctx(enabled)
        ac = c.app.app_context()
        ac.push()
        _db.create_all()
        ctxs.append(ac)
        return c

    yield _build
    # On Postgres every app shares one database: end every app's session and close its pooled
    # connections before dropping, or an idle transaction of one app blocks another's DROP.
    apps = [ac.app for ac in ctxs]
    for ac in reversed(ctxs):
        _db.session.remove()
        _db.engine.dispose()
        ac.pop()
    for app in reversed(apps):
        with app.app_context():
            _db.drop_all()
            _db.session.remove()
            _db.engine.dispose()


# --- parsing / validation ---------------------------------------------------------------
@pytest.mark.parametrize("value, expected", [
    (None, None), ("", None), ("  ", None), ("all", None), ("ALL", None), ("*", None),
    ("none", []), (" None ", []), ("demo", ["demo"]), (" demo , x ,,demo", ["demo", "x"]),
    (["demo"], ["demo"]), (("a", "b"), ["a", "b"]), ([], []),
])
def test_parse_enabled(value, expected):
    assert registry.parse_enabled(value) == expected


def test_unknown_app_is_rejected():
    with pytest.raises(RuntimeError, match="unknown app"):
        create_app("testing", {"ENABLED_APPS": "demo,nope"})


def test_env_var_is_read():
    code = ("from platform_app import create_app; a = create_app('testing'); "
            "print(a.extensions['platform_apps']['enabled'])")
    env = dict(os.environ, ENABLED_APPS="none", PYTHONPATH=ROOT)
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip().splitlines()[-1] == "[]"


# --- default: everything on ------------------------------------------------------------
def test_default_enables_all_discovered(build):
    c = build(None)
    enabled = c.app.extensions["platform_apps"]["enabled"]
    assert sorted(enabled) == registry.app_names()                  # every discovered app ...
    assert enabled == [m.name for m in registry.manifests()]         # ... in manifest (nav) order
    assert "demo" in c.app.blueprints and "core" not in c.app.blueprints
    assert "greeting_posted" in enabled_tasks()


# --- core only ---------------------------------------------------------------------------
def test_none_disables_demo_everywhere(build):
    c = build("none")
    owner, driver = c.user("owner@test.local", "owner"), c.user("driver@test.local", "driver")
    hd = c.bearer(driver)
    assert c.app.extensions["platform_apps"]["enabled"] == []

    # pages and APIs of the demo app are gone
    assert c.post("/greetings", data={"name": "a", "message": "b"}).status_code == 404
    assert c.get("/api/greetings").status_code == 404
    assert c.get("/api/v1/greetings", headers=hd).status_code == 404
    assert c.get("/api/v1/products", headers=hd).status_code == 404
    paths = c.get("/openapi.json").json["paths"]
    assert not any(p.startswith(("/api/v1/greetings", "/api/v1/products")) for p in paths)
    assert "/api/v1/auth/token" in paths

    # "/" falls back to the core landing page; no demo nav entry
    home = c.get("/")
    assert home.status_code == 200
    html = home.data.decode()
    assert "No apps are enabled" in html and ">Greetings</a>" not in html
    assert 'class="brand" href="/"' in html

    # admin: no demo views, overview lists only core tables
    c.login(owner)
    assert c.get("/admin/admin_greetings/").status_code == 404
    admin_html = c.get("/admin/").data.decode()
    assert "Greetings" not in admin_html and "Products" not in admin_html
    assert "users" in admin_html

    # dashboard: no demo panel
    assert "Your greetings" not in c.get("/dashboard").data.decode()


def test_none_keeps_tables_and_queued_jobs(build):
    c = build("none")
    tables = set(inspect(_db.engine).get_table_names())
    assert {"greetings", "products", "users", "jobs"} <= tables

    assert "greeting_posted" in TASKS and "greeting_posted" not in enabled_tasks()
    with pytest.raises(KeyError, match="disabled"):
        enqueue("greeting_posted", greeting_id=1)
    r = c.app.test_cli_runner().invoke(args=["jobs", "enqueue", "greeting_posted"])
    assert r.exit_code != 0 and "disabled" in r.output

    # a job written while demo was enabled waits instead of failing
    j = Job(name="greeting_posted", payload={"greeting_id": 1})
    _db.session.add(j)
    _db.session.commit()
    assert run_pending() == 0
    _db.session.refresh(j)
    assert j.status == "queued" and j.attempts == 0

    # the nightly digest only includes core contributors
    enqueue("nightly_digest")
    assert run_pending() == 1
    digest = _db.session.execute(_db.select(Job).filter_by(name="nightly_digest")).scalar()
    assert digest.result == {"pruned_jobs": 0}


def test_none_seed_skips_app_hooks(build):
    from platform_app.apps.demo.models import Greeting
    c = build("none")
    r = c.app.test_cli_runner().invoke(args=["seed"])
    assert r.exit_code == 0, r.output
    assert _db.session.execute(_db.select(Greeting)).first() is None


# --- a second app ------------------------------------------------------------------------
EXTRA_FILES = {
    "__init__.py": '''
        from platform_app.core.manifest import AppManifest, NavItem

        APP = AppManifest(name="zz_extra", title="Extra", description="Second test app",
                          nav=[NavItem("Extra", "zz_extra.index")], home_endpoint="zz_extra.index", order=200)
        SEEDED = []


        def seed():
            SEEDED.append(1)


        def dashboard_panel(user):
            return "<section class='card'>Extra panel</section>"
    ''',
    "views.py": '''
        from flask import Blueprint

        bp = Blueprint("zz_extra", __name__)


        @bp.get("/zz-extra")
        def index():
            return "extra page"
    ''',
    "api.py": '''
        from flask_smorest import Blueprint

        blp = Blueprint("zz_extra_api", __name__, url_prefix="/api/v1/zz-extra")


        @blp.get("")
        @blp.response(200)
        def ping():
            return {"ok": True}
    ''',
    "admin.py": '''
        from flask_admin import BaseView, expose

        from platform_app.core.admin import _deny, _owner_only


        class ExtraAdmin(BaseView):
            def is_accessible(self):
                return _owner_only()

            def inaccessible_callback(self, name, **kwargs):
                return _deny()

            @expose("/")
            def index(self):
                return "extra admin"


        def register(admin):
            admin.add_view(ExtraAdmin(name="Extra Tools", endpoint="zz_extra_admin"))
    ''',
    "jobs.py": '''
        from platform_app.core.jobs import job, nightly_contributor


        @job("zz_extra_ping")
        def ping():
            return {"pong": True}


        @nightly_contributor
        def extra_digest():
            return {"extra": 1}
    ''',
}


@pytest.fixture()
def extra_app(tmp_path):
    base = tmp_path / "zz_extra"
    base.mkdir()
    for name, src in EXTRA_FILES.items():
        (base / name).write_text(textwrap.dedent(src).lstrip())
    platform_app.apps.__path__.append(str(tmp_path))
    try:
        yield "zz_extra"
    finally:
        platform_app.apps.__path__.remove(str(tmp_path))
        for mod in [m for m in sys.modules if m.startswith("platform_app.apps.zz_extra")]:
            del sys.modules[mod]
        TASKS.pop("zz_extra_ping", None)
        NIGHTLY_CONTRIBUTORS[:] = [f for f in NIGHTLY_CONTRIBUTORS
                                   if not f.__module__.startswith("platform_app.apps.zz_extra")]


def test_only_second_app_enabled(build, extra_app):
    assert extra_app in registry.app_names()
    c = build("zz_extra")
    owner = c.user("owner@test.local", "owner")
    hd = c.bearer(owner)
    assert c.get("/zz-extra").data == b"extra page"
    assert c.get("/api/v1/zz-extra", headers=hd).json == {"ok": True}
    assert c.get("/api/v1/greetings", headers=hd).status_code == 404
    html = c.get("/").data.decode()  # no app serves "/": core landing page lists zz_extra
    assert 'data-app="zz_extra"' in html and 'data-app="demo"' not in html
    assert 'class="brand" href="/zz-extra"' in html  # first enabled manifest's home_endpoint

    assert c.get("/admin/zz_extra_admin/").status_code in (302, 401, 403)  # anonymous
    c.login(owner)
    assert c.get("/admin/zz_extra_admin/").data == b"extra admin"
    assert c.get("/admin/admin_greetings/").status_code == 404
    assert "Extra panel" in c.get("/dashboard").data.decode()

    assert "zz_extra_ping" in enabled_tasks() and "greeting_posted" not in enabled_tasks()
    enqueue("nightly_digest")
    enqueue("zz_extra_ping")
    assert run_pending() == 2
    digest = _db.session.execute(_db.select(Job).filter_by(name="nightly_digest")).scalar()
    assert digest.result == {"extra": 1, "pruned_jobs": 0}

    assert c.app.test_cli_runner().invoke(args=["seed"]).exit_code == 0
    assert sys.modules["platform_app.apps.zz_extra"].SEEDED == [1]


def test_two_apps_nav_order_and_isolation(build, extra_app):
    c = build("zz_extra,demo")
    assert c.app.extensions["platform_apps"]["enabled"] == ["demo", "zz_extra"]  # manifest order
    html = c.get("/").data.decode()  # demo owns "/"
    assert html.index(">Greetings</a>") < html.index(">Extra</a>")
    assert "demo" in c.app.blueprints and "core" not in c.app.blueprints

    # a later app built without zz_extra does not see its process-global task or contributor
    c2 = build("demo")
    with c2.app.app_context():
        assert "zz_extra_ping" in TASKS and "zz_extra_ping" not in enabled_tasks()
        assert c2.client.get("/zz-extra").status_code == 404


def test_flask_apps_command(build):
    c = build("none")
    r = c.app.test_cli_runner().invoke(args=["apps"])
    lines = r.output.splitlines()
    assert r.exit_code == 0 and len(lines) == len(registry.app_names())
    assert any(line.startswith("demo ") and " disabled " in line for line in lines)
    assert all(" disabled " in line for line in lines)
    r = build(None).app.test_cli_runner().invoke(args=["apps"])
    assert "demo             enabled   Demo: " in r.output


# --- every real app, alone ---------------------------------------------------------------
# Core API prefixes present whatever ENABLED_APPS says (P2.1 series; P3.0 watchlists, alerts, inbox;
# P3.5 search).
CORE_API = ("/api/v1/auth", "/api/v1/users", "/api/v1/series", "/api/v1/connectors", "/api/v1/ingest-runs",
            "/api/v1/watchlists", "/api/v1/alert-rules", "/api/v1/alert-events", "/api/v1/notifications",
            "/api/v1/search")


@pytest.mark.parametrize("name", registry.app_names())
def test_each_app_works_alone(build, name):
    """ENABLED_APPS=<one app>: its home page, nav entry and API work; no other app leaks in."""
    from flask import url_for
    c = build(name)
    owner = c.user("owner@test.local", "owner")
    hd = c.bearer(owner)
    mine = [b.url_prefix for b in registry.collect("api", "blp", [name])]
    others = [b.url_prefix for b in registry.collect("api", "blp", [n for n in registry.app_names() if n != name])]
    paths = c.get("/openapi.json").json["paths"]
    assert all(p.startswith(CORE_API + tuple(mine)) for p in paths), sorted(paths)
    for prefix in mine:
        assert prefix in paths and c.get(prefix, headers=hd).status_code == 200, prefix
    for prefix in others:
        assert c.get(prefix, headers=hd).status_code == 404, prefix

    c.login(owner)
    m = registry.manifest(name)
    if m.home_endpoint:
        with c.app.test_request_context():
            home = url_for(m.home_endpoint)
        r = c.get(home)
        assert r.status_code == 200, home
        html = r.data.decode()
        assert set(re.findall(r'data-app="([a-z0-9_]+)"', html)) <= {name}
        assert f'class="brand" href="{home}"' in html
    landing = c.get("/")
    assert landing.status_code == 200 and f'data-app="{name}"' in landing.data.decode()
