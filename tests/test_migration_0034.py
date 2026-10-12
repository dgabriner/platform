"""Migration 0034_pf_cmd_pro: nullable holding labels, scenario shocks, recipe lines.

Adding columns uses ALTER TABLE, not a table rebuild, so pf_transactions survive.
"""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0033_re_drive_minutes"
HEAD = "0034_pf_cmd_pro"
NEW_TABLES = {"pf_scenario_shocks", "cmd_recipe_lines"}
NEW_COLS = {"asset_class", "thesis_label"}


@pytest.fixture()
def app_at_0033(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'pro.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def test_0034_up_down_up_keeps_transactions(app_at_0033):
    assert not NEW_TABLES & set(inspect(db.engine).get_table_names())
    ws = db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()
    db.session.execute(text(
        "INSERT INTO pf_scenarios (workspace_id, name, rate_change_pct, inflation_pct, created_at) "
        "VALUES (:ws, 'MIG scenario (fake)', 0, 0, CURRENT_TIMESTAMP)"), {"ws": ws})
    db.session.execute(text(
        "INSERT INTO pf_holdings (workspace_id, symbol, quantity, cost_basis, created_at) "
        "VALUES (:ws, 'MIG', 10, 100, CURRENT_TIMESTAMP)"), {"ws": ws})
    db.session.commit()
    holding_id = db.session.execute(text("SELECT id FROM pf_holdings")).scalar()
    scenario_id = db.session.execute(text("SELECT id FROM pf_scenarios")).scalar()
    db.session.execute(text(
        "INSERT INTO pf_transactions (workspace_id, holding_id, date, kind, quantity, price, created_at) "
        "VALUES (:ws, :hid, '2026-01-01', 'buy', 10, 100, CURRENT_TIMESTAMP)"),
        {"ws": ws, "hid": holding_id})
    db.session.commit()
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    insp = inspect(db.engine)
    assert NEW_TABLES <= set(insp.get_table_names())
    assert NEW_COLS <= {c["name"] for c in insp.get_columns("pf_holdings")}
    labels = db.session.execute(text("SELECT asset_class, thesis_label FROM pf_holdings")).one()
    assert labels == (None, None)
    assert db.session.execute(text("SELECT count(*) FROM pf_transactions")).scalar() == 1
    db.session.execute(text(
        "INSERT INTO pf_scenario_shocks (workspace_id, scenario_id, factor, change_pct, created_at) "
        "VALUES (:ws, :sid, 'oil', 30, CURRENT_TIMESTAMP)"), {"ws": ws, "sid": scenario_id})
    db.session.execute(text(
        "INSERT INTO cmd_recipe_lines (workspace_id, recipe_name, ingredient_name, weight, created_at) "
        "VALUES (:ws, 'SourFlour', 'Flour', 10, CURRENT_TIMESTAMP)"), {"ws": ws})
    db.session.commit()
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    insp = inspect(db.engine)
    assert not NEW_TABLES & set(insp.get_table_names())
    assert not NEW_COLS & {c["name"] for c in insp.get_columns("pf_holdings")}
    assert db.session.execute(text("SELECT count(*) FROM pf_transactions")).scalar() == 1
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert NEW_TABLES <= set(inspect(db.engine).get_table_names())
    assert db.session.execute(text("SELECT count(*) FROM pf_transactions")).scalar() == 1
    assert db.session.execute(text("SELECT version_num FROM alembic_version")).scalar() == HEAD
