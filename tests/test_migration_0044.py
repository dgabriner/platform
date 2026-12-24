"""Migration 0044_meal_kitchen: additive kitchen tables and columns."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0040_cmd_procurement"
HEAD = "0044_meal_kitchen"
NEW_TABLES = {
    "meal_ingredient_groups", "meal_recipe_steps", "meal_recipe_versions", "meal_recipe_notes",
    "meal_substitutions", "meal_nutrition_targets", "meal_day_kinds", "meal_leftovers",
    "meal_food_prices", "meal_staple_lists", "meal_staple_items", "meal_experiments",
    "meal_experiment_runs", "meal_kitchen_events", "meal_event_dishes",
}


@pytest.fixture()
def app_at_0038(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'kitchen.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def test_0039_up_down_up_keeps_recipes(app_at_0038):
    assert not NEW_TABLES & set(inspect(db.engine).get_table_names())
    ws = db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()
    db.session.execute(text(
        "INSERT INTO meal_recipes (workspace_id, name, servings, ingredients, created_at) "
        "VALUES (:ws, 'MIG loaf (fake)', 1, '500 g flour', CURRENT_TIMESTAMP)"), {"ws": ws})
    db.session.commit()
    before = db.session.execute(text("SELECT name, servings, ingredients FROM meal_recipes")).all()
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert NEW_TABLES <= set(inspect(db.engine).get_table_names())
    cols = {c["name"] for c in inspect(db.engine).get_columns("meal_recipes")}
    assert {"cook_minutes", "ferment_minutes", "version"} <= cols
    rid = db.session.execute(text("SELECT id FROM meal_recipes")).scalar()
    db.session.execute(text(
        "INSERT INTO meal_recipe_steps (workspace_id, recipe_id, position, kind, instruction, created_at) "
        "VALUES (:ws, :r, 0, 'mix', 'Mix the dough.', CURRENT_TIMESTAMP)"), {"ws": ws, "r": rid})
    db.session.commit()
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    assert not NEW_TABLES & set(inspect(db.engine).get_table_names())
    assert db.session.execute(text("SELECT name, servings, ingredients FROM meal_recipes")).all() == before
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert NEW_TABLES <= set(inspect(db.engine).get_table_names())
    assert db.session.execute(text("SELECT version_num FROM alembic_version")).scalar() == HEAD
