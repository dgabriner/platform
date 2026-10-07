"""Migration 0029_pf_transactions: additive portfolio transactions table (C5)."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0028_wd_related_theses"
HEAD = "0029_pf_transactions"


@pytest.fixture()
def app_at_0028(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'tx.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def _holding_count():
    return db.session.execute(text("SELECT count(*) FROM pf_holdings")).scalar()


def test_0029_up_down_up_keeps_holdings(app_at_0028):
    assert "pf_transactions" not in set(inspect(db.engine).get_table_names())
    ws = db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()
    db.session.execute(text(
        "INSERT INTO pf_holdings (workspace_id, symbol, quantity, created_at) "
        "VALUES (:ws, 'MIG-A', 3, CURRENT_TIMESTAMP)"), {"ws": ws})
    db.session.commit()
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    cols = {c["name"] for c in inspect(db.engine).get_columns("pf_transactions")}
    assert {"id", "workspace_id", "holding_id", "date", "kind", "quantity", "price", "amount",
            "notes", "created_at", "updated_at"} == cols
    hid = db.session.execute(text("SELECT id FROM pf_holdings WHERE symbol = 'MIG-A'")).scalar()
    db.session.execute(text(
        "INSERT INTO pf_transactions (workspace_id, holding_id, date, kind, quantity, price, created_at) "
        "VALUES (:ws, :hid, '2025-01-02', 'buy', 3, 10, CURRENT_TIMESTAMP)"), {"ws": ws, "hid": hid})
    db.session.commit()
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    assert "pf_transactions" not in set(inspect(db.engine).get_table_names())
    assert _holding_count() == 1   # existing holdings untouched
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert "pf_transactions" in set(inspect(db.engine).get_table_names())
    assert _holding_count() == 1
    assert db.session.execute(text("SELECT version_num FROM alembic_version")).scalar() == HEAD
