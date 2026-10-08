"""Migration 0031_meal_c8_foods_plan_shop: additive Meal Planner tables (C8)."""
import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV = "0030_re_watch_changes"
HEAD = "0031_meal_c8_foods_plan_shop"
NEW_TABLES = {"meal_foods", "meal_nutrients", "meal_recipe_ingredients", "meal_pantry_items", "meal_plans",
              "meal_shopping_lists", "meal_shopping_items"}


@pytest.fixture()
def app_at_0030(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'meals.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def _recipes():
    return db.session.execute(text("SELECT name, servings, ingredients FROM meal_recipes ORDER BY id")).all()


def test_0031_up_down_up_keeps_recipes(app_at_0030):
    assert not NEW_TABLES & set(inspect(db.engine).get_table_names())
    ws = db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()
    db.session.execute(text(
        "INSERT INTO meal_recipes (workspace_id, name, servings, ingredients, created_at) "
        "VALUES (:ws, 'MIG soup (fake)', 4, '1 onion', CURRENT_TIMESTAMP)"), {"ws": ws})
    db.session.commit()
    before = _recipes()
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert NEW_TABLES <= set(inspect(db.engine).get_table_names())
    rid = db.session.execute(text("SELECT id FROM meal_recipes")).scalar()
    db.session.execute(text(
        "INSERT INTO meal_foods (workspace_id, fdc_id, description, store_section, source, created_at) "
        "VALUES (:ws, 170000, 'Onions, raw', 'produce', 'fdc_file', CURRENT_TIMESTAMP)"), {"ws": ws})
    fid = db.session.execute(text("SELECT id FROM meal_foods")).scalar()
    db.session.execute(text(
        "INSERT INTO meal_nutrients (workspace_id, food_id, number, name, unit, amount) "
        "VALUES (:ws, :f, '208', 'Energy', 'kcal', 40.0)"), {"ws": ws, "f": fid})
    db.session.execute(text(
        "INSERT INTO meal_recipe_ingredients (workspace_id, recipe_id, food_id, grams, position, created_at) "
        "VALUES (:ws, :r, :f, 110.0, 0, CURRENT_TIMESTAMP)"), {"ws": ws, "r": rid, "f": fid})
    db.session.execute(text(
        "INSERT INTO meal_pantry_items (workspace_id, food_id, grams, created_at) "
        "VALUES (:ws, :f, 50.0, CURRENT_TIMESTAMP)"), {"ws": ws, "f": fid})
    db.session.execute(text(
        "INSERT INTO meal_plans (workspace_id, week_start, kcal_min, kcal_max, people, created_at) "
        "VALUES (:ws, '2026-10-05', 1800, 2200, 1, CURRENT_TIMESTAMP)"), {"ws": ws})
    db.session.execute(text(
        "INSERT INTO meal_shopping_lists (workspace_id, week_start, built_at, created_at) "
        "VALUES (:ws, '2026-10-05', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"), {"ws": ws})
    lid = db.session.execute(text("SELECT id FROM meal_shopping_lists")).scalar()
    db.session.execute(text(
        "INSERT INTO meal_shopping_items (workspace_id, list_id, food_id, name, store_section, needed_grams, "
        "pantry_grams, buy_grams, checked, position) "
        "VALUES (:ws, :l, :f, 'Onions, raw', 'produce', 110, 50, 60, 0, 0)"), {"ws": ws, "l": lid, "f": fid})
    db.session.commit()
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
    assert _recipes() == before
    db.session.remove()

    flask_migrate.downgrade(revision=PREV)
    assert not NEW_TABLES & set(inspect(db.engine).get_table_names())
    assert _recipes() == before                            # existing recipes untouched
    db.session.remove()

    flask_migrate.upgrade(revision=HEAD)
    assert NEW_TABLES <= set(inspect(db.engine).get_table_names())
    assert _recipes() == before
    assert db.session.execute(text("SELECT version_num FROM alembic_version")).scalar() == HEAD
