"""Alembic batch mode on SQLite rebuilds a table (copy, DROP, rename). With
PRAGMA foreign_keys=ON that DROP cascade-deletes child rows, so migrations/env.py turns
foreign keys OFF for the migration and back ON afterwards. These tests run a throwaway
batch rebuild of pb_projects through the real env.py and check the child task survives."""
import shutil
import textwrap

import flask_migrate
import pytest
from alembic.script import ScriptDirectory
from flask import current_app
from sqlalchemy import text

from platform_app import create_app
from platform_app.core.extensions import db

MIGRATIONS = __import__("pathlib").Path(__file__).resolve().parent.parent / "migrations"
PROBE_REV = "9999_fk_probe"


@pytest.fixture()
def probe_app(tmp_path):
    """File-backed SQLite app plus a copy of migrations/ (same env.py) with one extra
    revision on top of head that rebuilds pb_projects in batch mode, up and down."""
    mig = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS, mig, ignore=shutil.ignore_patterns("__pycache__"))
    url = f"sqlite:///{tmp_path / 'fk.db'}"
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": url})
    with app.app_context():
        head = ScriptDirectory.from_config(
            current_app.extensions["migrate"].migrate.get_config(str(mig))).get_current_head()
    (mig / "versions" / f"{PROBE_REV}.py").write_text(textwrap.dedent(f'''\
        from alembic import op
        import sqlalchemy as sa

        revision = "{PROBE_REV}"
        down_revision = "{head}"
        branch_labels = None
        depends_on = None


        def upgrade():
            with op.batch_alter_table("pb_projects", recreate="always") as batch_op:
                batch_op.add_column(sa.Column("fk_probe", sa.Integer(), nullable=True))


        def downgrade():
            with op.batch_alter_table("pb_projects", recreate="always") as batch_op:
                batch_op.drop_column("fk_probe")
        '''))
    app.mig_dir = str(mig)
    app.head = head
    return app


def _fk_pragma():
    with db.engine.connect() as conn:
        return conn.exec_driver_sql("PRAGMA foreign_keys").scalar()


def _count(table):
    return db.session.execute(text(f"SELECT count(*) FROM {table}")).scalar()


def test_batch_rebuild_of_parent_keeps_child_rows(probe_app):
    from platform_app.apps.projects.models.project import Project
    from platform_app.apps.projects.models.task import Task
    from platform_app.core.testing import make_row

    with probe_app.app_context():
        flask_migrate.upgrade(directory=probe_app.mig_dir, revision=probe_app.head)
        project = make_row(Project, name="Survives rebuild")
        task = make_row(Task, project_id=project.id, title="Child task")
        project_id, task_id = project.id, task.id
        db.session.remove()

        # upgrade rebuilds pb_projects (adds a column), downgrade rebuilds it again (drops it)
        flask_migrate.upgrade(directory=probe_app.mig_dir, revision=PROBE_REV)
        assert "fk_probe" in {c["name"] for c in db.inspect(db.engine).get_columns("pb_projects")}
        assert _count("pb_tasks") == 1
        db.session.remove()
        flask_migrate.downgrade(directory=probe_app.mig_dir, revision=probe_app.head)
        assert "fk_probe" not in {c["name"] for c in db.inspect(db.engine).get_columns("pb_projects")}

        task = db.session.get(Task, task_id)
        assert task is not None and task.project_id == project_id
        assert db.session.get(Project, project_id).name == "Survives rebuild"
        with db.engine.connect() as conn:
            assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
        db.session.remove()


def test_app_runtime_keeps_foreign_keys_on_after_migrating(probe_app):
    from platform_app.apps.projects.models.project import Project
    from platform_app.apps.projects.models.task import Task
    from platform_app.core.testing import make_row

    with probe_app.app_context():
        flask_migrate.upgrade(directory=probe_app.mig_dir, revision=PROBE_REV)
        flask_migrate.downgrade(directory=probe_app.mig_dir, revision=probe_app.head)
        # the pooled connection the migration used is handed back with FKs restored ...
        assert _fk_pragma() == 1
        # ... and so is a brand new connection
        db.engine.dispose()
        assert _fk_pragma() == 1

        # enforcement is real: a raw parent delete still cascades to the child
        project = make_row(Project, name="Cascade after migrate")
        task = make_row(Task, project_id=project.id, title="Goes with parent")
        task_id = task.id
        db.session.execute(db.delete(Project).where(Project.id == project.id))
        db.session.commit()
        assert db.session.get(Task, task_id) is None
        db.session.remove()
