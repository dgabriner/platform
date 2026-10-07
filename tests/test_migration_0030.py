"""Migration 0030_re_watch_changes: additive real estate watch areas, change log and listing
fields (C7)."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0029_pf_transactions"
HEAD = "0030_re_watch_changes"
NEW_TABLES = {"re_watch_areas", "re_changes"}
NEW_COLS = {"kind", "apn", "listing_status", "source", "source_ref", "source_updated_on"}


@pytest.fixture()
def app_at_0029(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 're.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def _props():
    return db.session.execute(text("SELECT name, price, acreage FROM re_properties ORDER BY id")).all()


def test_0030_up_down_up_keeps_properties(app_at_0029):
    assert not NEW_TABLES & set(inspect(db.engine).get_table_names())
    ws = db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()
    db.session.execute(text(
        "INSERT INTO re_properties (workspace_id, name, status, price, acreage, created_at) "
        "VALUES (:ws, 'MIG parcel (fake)', 'new', 100000, 4, CURRENT_TIMESTAMP)"), {"ws": ws})
    db.session.commit()
    before = _props()
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    insp = inspect(db.engine)
    assert NEW_TABLES <= set(insp.get_table_names())
    assert NEW_COLS <= {c["name"] for c in insp.get_columns("re_properties")}
    assert db.session.execute(text("SELECT kind, listing_status, source FROM re_properties")).one() == \
        ("listing", None, None)                             # existing rows default to listing
    pid = db.session.execute(text("SELECT id FROM re_properties")).scalar()
    db.session.execute(text(
        "INSERT INTO re_watch_areas (workspace_id, name, center_lat, center_lon, radius_miles, enabled, created_at) "
        "VALUES (:ws, 'MIG area (fake)', 38.5, -122.2, 50, 1, CURRENT_TIMESTAMP)"), {"ws": ws})
    aid = db.session.execute(text("SELECT id FROM re_watch_areas")).scalar()
    db.session.execute(text(
        "INSERT INTO re_changes (workspace_id, property_id, kind, source, observed_on, alert, watch_area_id, created_at) "
        "VALUES (:ws, :pid, 'area_match', 'app', '2026-10-07', 1, :aid, CURRENT_TIMESTAMP)"),
        {"ws": ws, "pid": pid, "aid": aid})
    db.session.commit()
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
    assert _props() == before
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    insp = inspect(db.engine)
    assert not NEW_TABLES & set(insp.get_table_names())
    assert not NEW_COLS & {c["name"] for c in insp.get_columns("re_properties")}
    assert _props() == before                              # existing properties untouched
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert NEW_TABLES <= set(inspect(db.engine).get_table_names())
    assert _props() == before
    assert db.session.execute(text("SELECT version_num FROM alembic_version")).scalar() == HEAD
