"""Migration 0028_wd_related_theses: additive related-thesis edges table."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0027_wd_feeds_news"
HEAD = "0028_wd_related_theses"


@pytest.fixture()
def app_at_0027(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'rel.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def test_0028_up_down_up(app_at_0027):
    tables_before = set(inspect(db.engine).get_table_names())
    assert "wd_related_theses" not in tables_before
    assert "wd_theses" in tables_before
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    tables = set(inspect(db.engine).get_table_names())
    assert "wd_related_theses" in tables
    cols = {c["name"] for c in inspect(db.engine).get_columns("wd_related_theses")}
    assert {"id", "from_thesis_id", "to_thesis_id", "role", "note", "workspace_id",
            "created_at"} <= cols
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    assert "wd_related_theses" not in set(inspect(db.engine).get_table_names())
    # Prior worlddata tables survive.
    assert {"wd_theses", "wd_claims", "wd_feeds", "wd_news_items"} <= set(
        inspect(db.engine).get_table_names())
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert "wd_related_theses" in set(inspect(db.engine).get_table_names())
    ver = db.session.execute(text("SELECT version_num FROM alembic_version")).scalar()
    assert ver == HEAD
