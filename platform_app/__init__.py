"""Application factory: core modules + every app discovered under platform_app/apps/."""
import os

from dotenv import load_dotenv
from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from platform_app.core.badges import data_badge_markup
from platform_app.core.data.provenance import series_badge_markup
from platform_app.core.extensions import db, migrate

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def create_app(env: str | None = None, overrides: dict | None = None) -> Flask:
    """Create the app. `env` picks a config class (else APP_ENV, default development)."""
    load_dotenv(os.path.join(BASE_DIR, ".env"), override=False)
    # Optional profile file, e.g. ENV_FILE=.env.postgres (overrides .env keys).
    env_file = os.environ.get("ENV_FILE")
    if env_file:
        path = env_file if os.path.isabs(env_file) else os.path.join(BASE_DIR, env_file)
        load_dotenv(path, override=True)
    # Config class attributes read os.environ at import time. Reload so values loaded just above
    # (.env, ENV_FILE) apply even if something imported the module earlier (pytest collection
    # does), otherwise TestingConfig silently keeps the in-memory SQLite default.
    import importlib

    from platform_app.core import config as config_module
    get_config = importlib.reload(config_module).get_config

    cfg = get_config(env)
    cfg.validate()
    app = Flask(__name__, template_folder="core/templates", static_folder="core/static")
    app.config.from_object(cfg)
    if app.config.get("TESTING"):
        from platform_app.core.config import normalize_db_url
        # Per-run Postgres DB from conftest (before overrides so a deliberate
        # bad override still trips the safety guard). Skip when ENV_FILE (or
        # similar) already pointed TestingConfig at SQLite.
        isolated = os.environ.get("TEST_DATABASE_URL_ISOLATED")
        if isolated and str(app.config.get("SQLALCHEMY_DATABASE_URI", "")).startswith("postgres"):
            app.config["SQLALCHEMY_DATABASE_URI"] = normalize_db_url(isolated)
    if overrides:
        app.config.update(overrides)
    if app.config.get("TESTING"):
        from platform_app.core.config import assert_safe_test_database_uri
        assert_safe_test_database_uri(app.config["SQLALCHEMY_DATABASE_URI"])
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
        # wait for locks instead of failing when several workers write at once
        opts = dict(app.config.get("SQLALCHEMY_ENGINE_OPTIONS") or {})
        opts.setdefault("connect_args", {"timeout": 15})
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = opts

    from platform_app.core.observability import init_observability
    init_observability(app)

    db.init_app(app)
    from platform_app.core.extensions import enable_sqlite_foreign_keys
    enable_sqlite_foreign_keys()  # SQLite: honor ondelete=CASCADE on raw/bulk deletes
    migrate.init_app(app, db, directory=os.path.join(BASE_DIR, "migrations"),
                     render_as_batch=True, compare_type=True)

    from platform_app.core import models  # noqa: F401  (core models)
    from platform_app.core import registry
    registry.load_models()  # apps/<name>/models: ALL discovered apps (one schema for Alembic)
    enabled = registry.resolve_enabled(app.config.get("ENABLED_APPS"))
    app.extensions["platform_apps"] = {"enabled": enabled}
    from platform_app.core.auth.security import setup_auth
    setup_auth(app)
    from platform_app.core.workspaces import init_workspaces
    init_workspaces(app)  # current workspace per request (header, session, first membership)

    from platform_app.core.auth.routes import bp as auth_bp
    app.register_blueprint(auth_bp)
    from platform_app.core.auth.settings import bp as settings_bp
    app.register_blueprint(settings_bp)
    from platform_app.core.alerts.views import bp as alerts_bp
    from platform_app.core.notify import init_notify
    from platform_app.core.notify.views import bp as notify_bp
    app.register_blueprint(alerts_bp)   # watchlists and alert rules (core, every workspace)
    app.register_blueprint(notify_bp)   # in-app inbox
    from platform_app.core.search.views import bp as search_bp
    app.register_blueprint(search_bp)   # /search across enabled apps (P3.5)
    from platform_app.core.home_view import bp as home_bp
    app.register_blueprint(home_bp)     # /home dashboard (not named "core": that name stays free)
    init_notify(app)
    for bp in registry.collect("views", "bp", enabled):  # enabled apps' views.py pages
        app.register_blueprint(bp)
    for bp in registry.collect("ui", "bp", enabled):  # generated page CRUD (flask new-feature)
        app.register_blueprint(bp)
    from platform_app.core.web import homebase_bp
    app.register_blueprint(homebase_bp)  # the core landing page, always at /homebase
    if not any(rule.rule == "/" for rule in app.url_map.iter_rules()):
        root = registry.site_root_endpoint(app)
        if root and root in app.view_functions:  # an app claims the site root: "/" shows its home
            app.add_url_rule("/", endpoint="site_root", view_func=app.view_functions[root])
        else:
            from platform_app.core.web import bp as core_web_bp  # landing page when no app owns "/"
            app.register_blueprint(core_web_bp)

    # templates: core/templates first, then each app's templates/ folder
    from jinja2 import ChoiceLoader, FileSystemLoader
    app.jinja_loader = ChoiceLoader(
        [FileSystemLoader(os.path.join(os.path.dirname(__file__), "core", "templates"))]
        + [FileSystemLoader(p) for p in registry.template_folders(enabled)])

    def home_url():
        """Brand/home link: HOME_ENDPOINT, else the first enabled app's manifest home, else '/'."""
        from flask import url_for
        from werkzeug.routing import BuildError
        endpoint = registry.home_endpoint(app)
        try:
            return url_for(endpoint) if endpoint else "/"
        except BuildError:
            return "/"

    def app_nav():
        """Nav entries from enabled app manifests, filtered by role and the user's app toggles."""
        from flask_login import current_user
        from platform_app.core.auth.settings import hidden_apps_for
        hidden = hidden_apps_for(current_user)
        return [item for item in registry.nav_items(current_user) if item["app"] not in hidden]

    from platform_app.core.example import is_example_row, row_badge
    app.jinja_env.globals.update(home_url=home_url, app_nav=app_nav, data_badge=data_badge_markup,
                                 series_badge=series_badge_markup,
                                 row_badge=row_badge, is_example_row=is_example_row)

    from platform_app.core.api import init_api
    init_api(app)

    from platform_app.core.admin import init_admin
    init_admin(app)

    from platform_app.core.connectors import load_connectors
    load_connectors(app)  # core connectors + enabled apps' connectors modules

    from platform_app.core.jobs import init_jobs
    init_jobs(app)

    from platform_app.core.cli import register_cli
    register_cli(app)

    from platform_app.core.utils import active_display_tz, to_local

    @app.template_filter("localtime")
    def _localtime(dt, fmt="%b %d, %Y %I:%M %p"):
        loc = to_local(dt, active_display_tz(app.config["DISPLAY_TZ"]))
        return loc.strftime(fmt) + " " + loc.tzname() if loc else ""

    _trust_one_proxy(app)
    return app


def _trust_one_proxy(app):
    """Trust the proxy chain when FORWARDED_ALLOW_IPS is set (Render, a tunnel, PythonAnywhere).

    Unset on a machine that is reached directly. Only X-Forwarded-For and -Proto are trusted:
    -Host and -Prefix are client-controllable on some hosts and would let a request rewrite
    url_for(..., _external=True) links (password reset mail) or SCRIPT_NAME, so they stay 0.
    PROXY_FOR_HOPS (default 1, at most 5) is how many proxies append to X-Forwarded-For.
    ProxyFix takes the value that many places from the right, so a client-sent leading value
    is never trusted. Verify the hop count on the real host (docs/self-host.md) before
    relying on request.remote_addr for rate limits.
    """
    if not os.environ.get("FORWARDED_ALLOW_IPS", "").strip():
        return
    from platform_app.core.config import env_int
    hops = env_int("PROXY_FOR_HOPS", 1, min=1, max=5)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=1, x_host=0, x_prefix=0)
