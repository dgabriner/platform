"""SQLite must enforce foreign keys (PRAGMA foreign_keys=ON) so ondelete=CASCADE works
for raw/bulk deletes, not only ORM relationship cascades."""
import pytest

from platform_app.core.extensions import db


@pytest.fixture()
def sqlite_only(app):
    if db.engine.dialect.name != "sqlite":
        pytest.skip("SQLite-only: foreign_keys pragma")


def test_pragma_foreign_keys_is_on(app, sqlite_only):
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1


def test_raw_delete_cascades_tasks_when_project_deleted(app, db, sqlite_only):
    from platform_app.apps.projects.models.project import Project
    from platform_app.apps.projects.models.task import Task
    from platform_app.core.testing import make_row

    project = make_row(Project, name="Cascade me")
    task = make_row(Task, project_id=project.id, title="Child task")
    task_id, project_id = task.id, project.id
    # Bypass ORM relationship cascade: DELETE at SQL level relies on ondelete=CASCADE
    db.session.execute(db.delete(Project).where(Project.id == project_id))
    db.session.commit()
    assert db.session.get(Project, project_id) is None
    assert db.session.get(Task, task_id) is None


def test_raw_delete_cascades_plan_entries_when_recipe_deleted(app, db, sqlite_only):
    from datetime import date

    from platform_app.apps.meals.models.plan_entry import PlanEntry
    from platform_app.apps.meals.models.recipe import Recipe
    from platform_app.core.testing import make_row

    recipe = make_row(Recipe, name="Cascade recipe")
    entry = make_row(PlanEntry, recipe_id=recipe.id, day=date(2026, 10, 6), meal="dinner")
    entry_id, recipe_id = entry.id, recipe.id
    db.session.execute(db.delete(Recipe).where(Recipe.id == recipe_id))
    db.session.commit()
    assert db.session.get(Recipe, recipe_id) is None
    assert db.session.get(PlanEntry, entry_id) is None
