"""Migration 0042_re_acquisition_workbench: additive desk, dossier, compare and scenario tables."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0047_brk_negotiations"
HEAD = "0042_re_acquisition_workbench"
NEW_TABLES = {
    "re_desks", "re_dossier_facts", "re_saved_searches", "re_compare_sets",
    "re_compare_members", "re_scenarios", "re_activities",
}
BROKERAGE_TABLES = {"brk_market_refs", "brk_members"}


@pytest.fixture()
def app_at_prev(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 're42.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def test_0042_up_down_up_keeps_properties_and_brokerage(app_at_prev):
    tables = set(inspect(db.engine).get_table_names())
    assert not NEW_TABLES & tables
    assert BROKERAGE_TABLES <= tables
    ws = db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()
    db.session.execute(text(
        "INSERT INTO re_properties (workspace_id, name, status, price, acreage, created_at) "
        "VALUES (:ws, 'MIG workbench (fake)', 'watching', 100000, 4, CURRENT_TIMESTAMP)"), {"ws": ws})
    db.session.commit()
    pid = db.session.execute(text("SELECT id FROM re_properties")).scalar()
    db.session.execute(text(
        "INSERT INTO re_changes (workspace_id, property_id, kind, source, observed_on, alert, created_at) "
        "VALUES (:ws, :pid, 'created', 'app', '2026-12-23', 0, CURRENT_TIMESTAMP)"),
        {"ws": ws, "pid": pid})
    db.session.commit()
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    tables = set(inspect(db.engine).get_table_names())
    assert NEW_TABLES <= tables
    assert BROKERAGE_TABLES <= tables
    assert db.session.execute(text("SELECT name, status FROM re_properties")).one() == (
        "MIG workbench (fake)", "watching")
    assert db.session.execute(text("SELECT property_id FROM re_changes")).scalar() == pid
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    tables = set(inspect(db.engine).get_table_names())
    assert not NEW_TABLES & tables
    assert BROKERAGE_TABLES <= tables
    assert db.session.execute(text("SELECT property_id FROM re_changes")).scalar() == pid
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert db.session.execute(text("SELECT version_num FROM alembic_version")).scalar() == HEAD
    assert db.session.execute(text("SELECT property_id FROM re_changes")).scalar() == pid
    assert BROKERAGE_TABLES <= set(inspect(db.engine).get_table_names())


def test_0042_is_the_single_head_on_0047():
    app = create_app("testing")
    with app.app_context():
        from alembic.script import ScriptDirectory
        script = ScriptDirectory.from_config(app.extensions["migrate"].migrate.get_config())
        # test-change: 0043 is the single head after the opportunities engine.
        # test-change: 0044 is the single head after the meals kitchen.
        # test-change: 0045 is the single head after projects OS.
        # test-change: 0046 is the single head after World Data research OS.
        assert script.get_heads() == ["0049_ash_pose_details"]  # test-change: ashtanga pose details 0049 is the new single head (was 0048)
        assert script.get_revision(HEAD).down_revision == PREV
        assert script.get_revision(PREV).down_revision == "0041_pf_research_terminal"
