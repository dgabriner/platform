"""Shared extension instances (initialised in create_app)."""
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_smorest import Api
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import MetaData

# Deterministic constraint names make Alembic migrations portable (SQLite batch mode + Postgres).
NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

db = SQLAlchemy(metadata=MetaData(naming_convention=NAMING))
migrate = Migrate()
login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message_category = "error"
api = Api()


_sqlite_fk_on = False


def enable_sqlite_foreign_keys():
    """Turn on SQLite foreign key enforcement on every new connection.

    SQLite defaults to foreign_keys=OFF, so ondelete=CASCADE is ignored for raw/bulk
    deletes until this runs. Postgres always enforces FKs. Idempotent.
    """
    global _sqlite_fk_on
    if _sqlite_fk_on:
        return
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    @event.listens_for(Engine, "connect")
    def _sqlite_fk(dbapi_conn, connection_record):
        # Detect SQLite by the DB-API connection (Pool _ConnectionRecord has no .dialect here).
        if type(dbapi_conn).__module__.split(".", 1)[0] != "sqlite3":
            return
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    _sqlite_fk_on = True

