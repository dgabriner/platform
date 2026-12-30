"""Migration 0048_ash_ashtanga: five additive reference tables, a clean round trip, and the
rules the schema itself enforces (order, one position per slot, value checks)."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from platform_app import create_app
from platform_app.core.extensions import db

PREV, HEAD = "0046_wd_research_os", "0048_ash_ashtanga"
TABLES = {"ash_series", "ash_sections", "ash_assets", "ash_poses", "ash_positions"}


@pytest.fixture()
def app_at_prev(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'ash48.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def test_0048_is_the_single_head_on_0046():
    app = create_app("testing")
    with app.app_context():
        from alembic.script import ScriptDirectory
        script = ScriptDirectory.from_config(app.extensions["migrate"].migrate.get_config())
        assert script.get_heads() == ["0049_ash_pose_details"]  # test-change: ashtanga pose details 0049 is the new single head (was HEAD)
        assert script.get_revision(HEAD).down_revision == PREV


def test_0048_is_additive_and_round_trips(app_at_prev):
    before = set(inspect(db.engine).get_table_names())
    assert not TABLES & before
    flask_migrate.upgrade(revision=HEAD)
    db.session.remove()
    insp = inspect(db.engine)
    assert TABLES <= set(insp.get_table_names())
    # reference content is shared: no workspace column anywhere, on purpose
    for table in TABLES:
        assert "workspace_id" not in {c["name"] for c in insp.get_columns(table)}
    flask_migrate.downgrade(revision=PREV)
    db.session.remove()
    assert set(inspect(db.engine).get_table_names()) == before
    flask_migrate.upgrade(revision=HEAD)
    db.session.remove()
    assert TABLES <= set(inspect(db.engine).get_table_names())


def _seed_minimum():
    db.session.execute(text(
        "INSERT INTO ash_series (id, slug, name, sort_order, review_status, created_at) "
        "VALUES (1, 's', 'S', 1, 'draft', '2026-01-01 00:00:00')"))
    db.session.execute(text(
        "INSERT INTO ash_sections (id, series_id, slug, name, sort_order, review_status, created_at) "
        "VALUES (1, 1, 'a', 'A', 1, 'draft', '2026-01-01 00:00:00')"))
    db.session.execute(text(
        "INSERT INTO ash_poses (id, slug, sanskrit_name, english_name, search_text, search_loose, review_status, "
        "created_at) VALUES (1, 'p', 'P', 'p', 'p', 'p', 'draft', '2026-01-01 00:00:00')"))
    db.session.commit()


def _position(row_id, key, sort_order, **extra):
    cols = {"id": row_id, "source_key": key, "section_id": 1, "pose_id": 1, "sort_order": sort_order,
            "english_label": "x", "note": "", "review_status": "draft", "created_at": "2026-01-01 00:00:00", **extra}
    db.session.execute(text(
        f"INSERT INTO ash_positions ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})"), cols)


@pytest.mark.parametrize("extra, sort_order", [
    ({}, 1),                          # the slot (section, 1) is already taken
    ({"breath": "hum"}, 2),
    ({"side": "up"}, 2),
    ({"vinyasa_count": 0}, 2),
    ({"hold_breaths": 0}, 2),
])
def test_schema_refuses_bad_positions(app_at_prev, extra, sort_order):
    flask_migrate.upgrade(revision=HEAD)
    db.session.remove()
    _seed_minimum()
    _position(1, "first", 1)
    db.session.commit()
    with pytest.raises(IntegrityError):
        _position(2, "second", sort_order, **extra)
        db.session.commit()
    db.session.rollback()
    _position(2, "second", 2, breath="inhale", side="left", vinyasa_count=3, hold_breaths=5)  # valid rows still go in
    db.session.commit()
