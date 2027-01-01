"""Migration 0049_ash_pose_details: two additive reference tables (pose details, pose photos), a clean
round trip, and the checks the schema enforces on photos."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from platform_app import create_app
from platform_app.core.extensions import db

PREV, HEAD = "0048_ash_ashtanga", "0049_ash_pose_details"
TABLES = {"ash_pose_details", "ash_pose_photos"}


@pytest.fixture()
def app_at_prev(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'ash49.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def test_0049_is_the_single_head_on_0048():
    app = create_app("testing")
    with app.app_context():
        from alembic.script import ScriptDirectory
        script = ScriptDirectory.from_config(app.extensions["migrate"].migrate.get_config())
        assert script.get_heads() == [HEAD]
        assert script.get_revision(HEAD).down_revision == PREV


def test_0049_is_additive_and_round_trips(app_at_prev):
    before = set(inspect(db.engine).get_table_names())
    columns_before = {t: {c["name"] for c in inspect(db.engine).get_columns(t)} for t in before}
    flask_migrate.upgrade(revision=HEAD)
    db.session.remove()
    insp = inspect(db.engine)
    assert set(insp.get_table_names()) == before | TABLES
    for table in before:  # nothing existing is altered
        assert {c["name"] for c in insp.get_columns(table)} == columns_before[table]
    for table in TABLES:  # shared reference content: no workspace column, on purpose
        assert "workspace_id" not in {c["name"] for c in insp.get_columns(table)}
    flask_migrate.downgrade(revision=PREV)
    db.session.remove()
    assert set(inspect(db.engine).get_table_names()) == before


@pytest.mark.parametrize("rank, match", [(0, "exact"), (1, "maybe")])
def test_schema_refuses_bad_photo_rows(app_at_prev, rank, match):
    flask_migrate.upgrade(revision=HEAD)
    db.session.execute(text(
        "INSERT INTO ash_poses (id, slug, sanskrit_name, english_name, search_text, search_loose, review_status, "
        "created_at) VALUES (1, 'p', 'P', 'p', 'p', 'p', 'draft', '2026-01-01 00:00:00')"))
    with pytest.raises(IntegrityError):
        db.session.execute(text(
            "INSERT INTO ash_pose_photos (source_key, pose_id, rank, source, page_url, download_url, license, match, "
            "hidden, review_status, created_at) VALUES ('k', 1, :rank, 's', 'https://a', 'https://b', 'CC0', :match, "
            "0, 'draft', '2026-01-01 00:00:00')"), {"rank": rank, "match": match})
    db.session.rollback()
