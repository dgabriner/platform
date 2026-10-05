"""Application factory."""
import os

from flask import Flask

from app.extensions import db, migrate

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def normalize_db_url(url: str) -> str:
    # Heroku-style postgres:// URLs -> SQLAlchemy + psycopg3 driver.
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-insecure-key"),
        SQLALCHEMY_DATABASE_URI=normalize_db_url(
            os.environ.get("DATABASE_URL", f"sqlite:///{os.path.join(BASE_DIR, 'hello.db')}")
        ),
        DISPLAY_TZ="America/Los_Angeles",
    )
    if overrides:
        app.config.update(overrides)

    db.init_app(app)
    migrate.init_app(app, db, directory=os.path.join(BASE_DIR, "migrations"),
                     render_as_batch=True, compare_type=True)

    from app import models  # noqa: F401  (register all models)
    from app.web.routes import bp as web_bp
    app.register_blueprint(web_bp)

    from app.utils import to_local

    @app.template_filter("localtime")
    def _localtime(dt, fmt="%b %d, %Y %I:%M %p"):
        loc = to_local(dt, app.config["DISPLAY_TZ"])
        return loc.strftime(fmt) + " " + loc.tzname() if loc else ""

    return app
