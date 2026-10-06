"""Application factory."""
import os

from dotenv import load_dotenv
from flask import Flask

from app.extensions import db, migrate

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def create_app(env: str | None = None, overrides: dict | None = None) -> Flask:
    """Create the app. `env` picks a config class (else APP_ENV, default development)."""
    load_dotenv(os.path.join(BASE_DIR, ".env"), override=False)
    # Optional profile file, e.g. ENV_FILE=.env.postgres (overrides .env keys).
    env_file = os.environ.get("ENV_FILE")
    if env_file:
        path = env_file if os.path.isabs(env_file) else os.path.join(BASE_DIR, env_file)
        load_dotenv(path, override=True)
    from app.config import get_config  # imported after .env so class attrs see env vars

    cfg = get_config(env)
    cfg.validate()
    app = Flask(__name__)
    app.config.from_object(cfg)
    if overrides:
        app.config.update(overrides)
    if app.config.get("TESTING"):
        from app.config import assert_safe_test_database_uri
        assert_safe_test_database_uri(app.config["SQLALCHEMY_DATABASE_URI"])
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
        # wait for locks instead of failing when several workers write at once
        opts = dict(app.config.get("SQLALCHEMY_ENGINE_OPTIONS") or {})
        opts.setdefault("connect_args", {"timeout": 15})
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = opts

    from app.observability import init_observability
    init_observability(app)

    db.init_app(app)
    migrate.init_app(app, db, directory=os.path.join(BASE_DIR, "migrations"),
                     render_as_batch=True, compare_type=True)

    from app import models  # noqa: F401  (register all models)
    from app.auth.security import setup_auth
    setup_auth(app)

    from app.web.routes import bp as web_bp
    from app.auth.routes import bp as auth_bp
    app.register_blueprint(web_bp)
    app.register_blueprint(auth_bp)

    from app.api import init_api
    init_api(app)

    from app.admin import init_admin
    init_admin(app)

    from app.jobs import init_jobs
    init_jobs(app)

    from app.cli import register_cli
    register_cli(app)

    from app.utils import to_local

    @app.template_filter("localtime")
    def _localtime(dt, fmt="%b %d, %Y %I:%M %p"):
        loc = to_local(dt, app.config["DISPLAY_TZ"])
        return loc.strftime(fmt) + " " + loc.tzname() if loc else ""

    return app
