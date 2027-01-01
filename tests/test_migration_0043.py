"""Migration 0043_opp_engine: additive columns and new opp_* tables. Existing rows survive."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0042_re_acquisition_workbench"
HEAD = "0043_opp_engine"
NEW_TABLES = {
    "opp_sources", "opp_categories", "opp_profiles", "opp_profile_facts", "opp_materials",
    "opp_saved_searches", "opp_score_weights", "opp_work_items", "opp_communications",
    "opp_followups", "opp_findings",
}


@pytest.fixture()
def app_at_prev(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'opp43.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def test_0043_up_down_up_keeps_existing_opportunity(app_at_prev):
    before = set(inspect(db.engine).get_table_names())
    ws = db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()
    db.session.execute(text(
        "INSERT INTO opp_opportunities (workspace_id, name, kind, status, owner_area, created_at) "
        "VALUES (:ws, 'Kept grant', 'grant', 'new', 'farm', CURRENT_TIMESTAMP)"), {"ws": ws})
    db.session.commit()

    flask_migrate.upgrade(revision=HEAD)
    db.session.remove()
    insp = inspect(db.engine)
    assert NEW_TABLES <= set(insp.get_table_names())
    cols = {c["name"] for c in insp.get_columns("opp_opportunities")}
    assert {"eligibility", "organization", "fingerprint", "source_id", "repayable"} <= cols
    row = db.session.execute(text(
        "SELECT name, status, eligibility FROM opp_opportunities WHERE name = 'Kept grant'"
    )).one()
    assert row[0] == "Kept grant" and row[1] == "new" and row[2] == "unknown"

    db.session.execute(text(
        "INSERT INTO opp_work_items (workspace_id, opportunity_id, kind, title, status, created_at) "
        "SELECT workspace_id, id, 'checklist', 'Need notice', 'open', CURRENT_TIMESTAMP "
        "FROM opp_opportunities WHERE name = 'Kept grant'"))
    db.session.commit()

    flask_migrate.downgrade(revision=PREV)
    db.session.remove()
    assert set(inspect(db.engine).get_table_names()) == before
    kept = db.session.execute(text("SELECT name, status FROM opp_opportunities")).one()
    assert kept[0] == "Kept grant" and kept[1] == "new"

    flask_migrate.upgrade(revision=HEAD)
    db.session.remove()
    assert "opp_findings" in inspect(db.engine).get_table_names()
    assert db.session.execute(text("SELECT count(*) FROM opp_opportunities")).scalar() == 1


def test_0043_is_the_single_head_on_0042():
    app = create_app("testing")
    with app.app_context():
        from alembic.script import ScriptDirectory
        script = ScriptDirectory.from_config(app.extensions["migrate"].migrate.get_config())
        # test-change: 0044 is the single head after the meals kitchen.
        # test-change: 0045 is the single head after projects OS.
        # test-change: 0046 is the single head after World Data research OS.
        assert script.get_heads() == ["0049_ash_pose_details"]  # test-change: ashtanga pose details 0049 is the new single head (was 0048)
        assert script.get_revision(HEAD).down_revision == PREV
        assert script.get_revision(PREV).down_revision == "0047_brk_negotiations"
