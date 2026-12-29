"""Migration 0046_wd_research_os: additive research tables; thesis children survive downgrade."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV, HEAD = "0045_pb_os_links", "0046_wd_research_os"


@pytest.fixture()
def app_at_prev(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'wd46.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def test_0046_is_the_single_head_on_0045():
    app = create_app("testing")
    with app.app_context():
        from alembic.script import ScriptDirectory
        script = ScriptDirectory.from_config(app.extensions["migrate"].migrate.get_config())
        assert script.get_heads() == ["0048_ash_ashtanga"]  # test-change: ashtanga 0048 is the new single head (0046 is no longer the head)
        assert script.get_revision(HEAD).down_revision == PREV


def test_0046_up_down_up_keeps_thesis_children(app_at_prev):
    before = set(inspect(db.engine).get_table_names())
    ws = db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()
    db.session.execute(text(
        "INSERT INTO wd_theses (title, status, created_at, workspace_id) "
        "VALUES ('Keep me', 'active', '2026-01-01 00:00:00', :ws)"), {"ws": ws})
    thesis_id = db.session.execute(text("SELECT id FROM wd_theses WHERE title = 'Keep me'")).scalar()
    db.session.execute(text(
        "INSERT INTO wd_claims (thesis_id, text, kind, expected_effect, created_at, workspace_id) "
        "VALUES (:tid, 'child claim', 'claim', 'watch', '2026-01-01 00:00:00', :ws)"),
        {"tid": thesis_id, "ws": ws})
    db.session.commit()

    flask_migrate.upgrade(revision=HEAD)
    db.session.remove()
    names = set(inspect(db.engine).get_table_names())
    assert {"wd_thesis_versions", "wd_research_questions", "wd_forecasts", "wd_research_jobs"} <= names
    thesis_cols = {c["name"] for c in inspect(db.engine).get_columns("wd_theses")}
    evidence_cols = {c["name"] for c in inspect(db.engine).get_columns("wd_evidence")}
    assert {"confidence", "next_review_at"} <= thesis_cols
    assert {"epistemic_kind", "review_status", "credibility"} <= evidence_cols

    flask_migrate.downgrade(revision=PREV)
    db.session.remove()
    assert set(inspect(db.engine).get_table_names()) == before
    claims = db.session.execute(text(
        "SELECT text FROM wd_claims WHERE thesis_id = :tid"), {"tid": thesis_id}).scalars().all()
    assert claims == ["child claim"]

    flask_migrate.upgrade(revision=HEAD)
    db.session.remove()
    claims = db.session.execute(text(
        "SELECT text FROM wd_claims WHERE thesis_id = :tid"), {"tid": thesis_id}).scalars().all()
    assert claims == ["child claim"]
