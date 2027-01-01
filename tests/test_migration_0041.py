"""Migration 0041_pf_research_terminal: additive books, cash, FX, journal; children survive."""
import flask_migrate
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV, HEAD = "0040_cmd_procurement", "0041_pf_research_terminal"


def test_0041_upgrade_downgrade_keeps_a_transaction(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": url})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        ws_id = db.session.execute(text("SELECT id FROM workspaces WHERE slug = 'default'")).scalar()
        db.session.execute(text(
            "INSERT INTO pf_holdings (id, symbol, quantity, workspace_id, created_at) "
            "VALUES (1, 'AAA', 2, :ws, '2026-01-01 00:00:00')"), {"ws": ws_id})
        db.session.execute(text(
            "INSERT INTO pf_transactions (id, holding_id, date, kind, quantity, price, workspace_id, created_at) "
            "VALUES (1, 1, '2026-01-02', 'buy', 2, 10, :ws, '2026-01-01 00:00:00')"), {"ws": ws_id})
        db.session.commit()
        flask_migrate.upgrade(revision=HEAD)
        insp = inspect(db.engine)
        assert "pf_portfolios" in insp.get_table_names()
        assert "pf_cash_movements" in insp.get_table_names()
        qty = db.session.execute(text("SELECT quantity FROM pf_transactions WHERE id = 1")).scalar()
        assert qty == 2
        flask_migrate.downgrade(revision=PREV)
        qty = db.session.execute(text("SELECT quantity FROM pf_transactions WHERE id = 1")).scalar()
        assert qty == 2
        flask_migrate.upgrade(revision=HEAD)
        qty = db.session.execute(text("SELECT quantity FROM pf_transactions WHERE id = 1")).scalar()
        assert qty == 2
        db.session.remove()


def test_0041_is_the_single_head_on_0040():
    app = create_app("testing")
    with app.app_context():
        from alembic.script import ScriptDirectory
        script = ScriptDirectory.from_config(app.extensions["migrate"].migrate.get_config())
        # test-change: 0045 is the single head after projects OS.
        # test-change: 0046 is the single head after World Data research OS.
        heads = script.get_heads()
        assert heads == ["0049_ash_pose_details"]  # test-change: ashtanga pose details 0049 is the new single head (was 0048)
        assert HEAD in {rev.revision for rev in script.walk_revisions(base=PREV, head=heads[0])}
        assert script.get_revision(HEAD).down_revision == PREV
