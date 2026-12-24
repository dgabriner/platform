"""Migration 0040_cmd_procurement: additive commodities procurement tables."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV, HEAD = "0039_brk_brokerage", "0040_cmd_procurement"


@pytest.fixture()
def app_at_prev(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'cmd.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def test_0040_is_the_single_head_on_0039():
    app = create_app("testing")
    with app.app_context():
        from alembic.script import ScriptDirectory
        script = ScriptDirectory.from_config(app.extensions["migrate"].migrate.get_config())
        # test-change: 0046 now sits on 0040, so 0040 is no longer the head.
        # Still one head, 0040 still directly on 0039, and 0040 is on that single head's line.
        heads = script.get_heads()
        assert heads == ["0046_wd_research_os"]  # test-change: 0046 is the single head
        assert HEAD in {rev.revision for rev in script.walk_revisions(base=PREV, head=heads[0])}
        assert script.get_revision(HEAD).down_revision == PREV


def test_0040_upgrade_downgrade_keeps_commodity(app_at_prev):
    ws = db.session.execute(text("SELECT id FROM workspaces WHERE slug = 'default'")).scalar()
    if ws is None:
        db.session.execute(text(
            "INSERT INTO workspaces (slug, name, created_at) VALUES ('default', 'Default', CURRENT_TIMESTAMP)"))
        db.session.commit()
        ws = db.session.execute(text("SELECT id FROM workspaces WHERE slug = 'default'")).scalar()
    db.session.execute(text(
        "INSERT INTO cmd_commodities (name, category, unit, watching, created_at, workspace_id) "
        "VALUES ('Keep wheat', 'grains', 'lb', 1, CURRENT_TIMESTAMP, :ws)"), {"ws": ws})
    db.session.commit()
    flask_migrate.upgrade(revision=HEAD)
    tables = set(inspect(db.engine).get_table_names())
    assert {"cmd_suppliers", "cmd_supplier_quotes", "cmd_consumption", "cmd_mill_profiles",
            "cmd_watch_lists", "cmd_watch_list_items"} <= tables
    name = db.session.execute(text("SELECT name FROM cmd_commodities WHERE name = 'Keep wheat'")).scalar()
    assert name == "Keep wheat"
    flask_migrate.downgrade(revision=PREV)
    tables = set(inspect(db.engine).get_table_names())
    assert "cmd_suppliers" not in tables
    name = db.session.execute(text("SELECT name FROM cmd_commodities WHERE name = 'Keep wheat'")).scalar()
    assert name == "Keep wheat"
    flask_migrate.upgrade(revision=HEAD)
