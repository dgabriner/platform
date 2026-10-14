"""Migration 0037_opp_opportunities: one new workspace-scoped table, nothing else changes."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0034_pf_cmd_pro"  # 0035 (#12) and 0036 (#13) are reserved and re-point later
HEAD = "0037_opp_opportunities"


@pytest.fixture()
def app_at_prev(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'opp.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def test_0037_up_down_up_keeps_other_tables(app_at_prev):
    before = set(inspect(db.engine).get_table_names())
    assert "opp_opportunities" not in before
    ws = db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()
    db.session.execute(text(
        "INSERT INTO pf_holdings (workspace_id, symbol, quantity, cost_basis, created_at) "
        "VALUES (:ws, 'MIG', 10, 100, CURRENT_TIMESTAMP)"), {"ws": ws})
    db.session.commit()

    flask_migrate.upgrade(revision=HEAD)
    db.session.remove()
    insp = inspect(db.engine)
    assert set(insp.get_table_names()) == before | {"opp_opportunities"}
    cols = {c["name"] for c in insp.get_columns("opp_opportunities")}
    assert {"workspace_id", "amount_min", "amount_max", "deadline", "owner_area"} <= cols
    assert any(ix["column_names"] == ["workspace_id"] for ix in insp.get_indexes("opp_opportunities"))

    flask_migrate.downgrade(revision=PREV)
    db.session.remove()
    assert set(inspect(db.engine).get_table_names()) == before
    assert db.session.execute(text("SELECT count(*) FROM pf_holdings")).scalar() == 1

    flask_migrate.upgrade(revision=HEAD)
    db.session.remove()
    assert "opp_opportunities" in inspect(db.engine).get_table_names()


def test_0037_is_the_single_head_on_0034():
    app = create_app("testing")
    with app.app_context():
        from alembic.script import ScriptDirectory
        cfg = app.extensions["migrate"].migrate.get_config()
        script = ScriptDirectory.from_config(cfg)
        assert script.get_heads() == [HEAD]
        assert script.get_revision(HEAD).down_revision == PREV
