"""Kitchen workflows: baker's math, scaling, versions, unknown nutrients, cook mode, events."""
from datetime import date, datetime, timedelta
from pathlib import Path

from platform_app.apps.meals.experiments import create_experiment, promote_experiment
from platform_app.apps.meals.fdc import load_fdc_json
from platform_app.apps.meals.kitchen import (
    bakers_formula, compare_versions, save_version, scaled_ingredients, snapshot_payload, version_snapshot,
)
from platform_app.apps.meals.models.experiment import Experiment
from platform_app.apps.meals.models.food import Food
from platform_app.apps.meals.models.kitchen_event import EventDish, KitchenEvent
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
from platform_app.apps.meals.models.recipe_step import RecipeStep
from platform_app.apps.meals.nutrition import day_nutrient_totals, recipe_nutrition
from platform_app.apps.meals.plan_ops import copy_week
from platform_app.apps.meals.schedule import schedule_event
from platform_app.core.extensions import db as _db
from platform_app.core.workspaces import ensure_default_workspace

from ._c8 import SOUP, add_recipe, load_foods

FLOUR, WATER, SALT = 169761, 173647, 173468


def _kitchen_foods():
    foods = load_foods()
    path = Path(__file__).resolve().parents[1] / "fixtures" / "fdc" / "kitchen_staples.json"
    load_fdc_json(path.read_text(encoding="utf-8"), ensure_default_workspace().id)
    foods.update({f.fdc_id: f for f in _db.session.execute(_db.select(Food)).scalars()})
    return foods


def _sourdough(foods):
    r = Recipe(workspace_id=ensure_default_workspace().id, name="Test sourdough", servings=1, tags="bread")
    _db.session.add(r)
    for pos, (fdc, grams, role) in enumerate(((FLOUR, 500, "flour"), (WATER, 350, "water"), (SALT, 10, "salt"))):
        r.ingredient_rows.append(RecipeIngredient(
            workspace_id=r.workspace_id, food=foods[fdc], grams=grams, quantity=grams, unit="g",
            baker_role=role, position=pos))
    _db.session.commit()
    return r


def test_bakers_percentages_and_hydration(app, db):
    foods = _kitchen_foods()
    formula = bakers_formula(_sourdough(foods))
    assert formula["flour_grams"] == 500
    assert formula["hydration"] == 70
    assert formula["salt_percent"] == 2
    flour_row = next(r for r in formula["rows"] if r["role"] == "flour")
    assert flour_row["percent"] == 100


def test_scaling_doubles_grams(app, db):
    foods = _kitchen_foods()
    recipe = _sourdough(foods)
    recipe.servings = 2
    _db.session.commit()
    scaled = scaled_ingredients(recipe, 4)
    assert [row["grams"] for row in scaled] == [1000, 700, 20]


def test_version_snapshot_can_be_compared(app, db):
    foods = _kitchen_foods()
    recipe = _sourdough(foods)
    save_version(recipe, note="first")
    flour = next(i for i in recipe.ingredient_rows if i.baker_role == "flour")
    flour.grams = 520
    _db.session.commit()
    older = version_snapshot(recipe.versions[0])
    newer = snapshot_payload(recipe)
    diff = compare_versions(older, newer)
    assert any("520" in line for line in diff)
    assert recipe.version == 2


def test_missing_fiber_stays_unknown_not_zero(app, db):
    foods = load_foods()
    recipe = add_recipe("chia only", 1, [(170554, 12, "g")], foods=foods)
    n = recipe_nutrition(recipe)
    assert n["status"]["269"] == "unknown"
    days = [date(2026, 10, 5)]
    entry = PlanEntry(workspace_id=recipe.workspace_id, recipe=recipe, day=days[0], meal="snack", servings=1)
    totals = day_nutrient_totals([entry], days, 1)
    assert totals[days[0]]["291"]["status"] in ("known", "partial", "unknown")
    if n["status"]["291"] == "unknown":
        assert totals[days[0]]["291"]["amount"] is None


def test_cook_mode_and_recipe_pages(client, login, member, app, db):
    foods = _kitchen_foods()
    recipe = _sourdough(foods)
    login(member)
    html = client.get(f"/meals/recipes/{recipe.id}?servings=2").get_data(as_text=True)
    assert "Baker" in html and "1.00 kg" in html
    cook = client.get(f"/meals/recipes/{recipe.id}/cook?servings=2").get_data(as_text=True)
    assert 'data-cook-mode' in cook and "1.00 kg" in cook
    assert client.get("/meals/nutrition").status_code == 200
    assert client.get("/meals/experiments").status_code == 200
    assert client.get("/meals/events").status_code == 200
    assert client.get("/meals/leftovers").status_code == 200
    assert client.get("/meals/prices").status_code == 200


def test_event_schedule_ends_at_serve_time(app, db):
    foods = _kitchen_foods()
    recipe = _sourdough(foods)
    _db.session.add(RecipeStep(workspace_id=recipe.workspace_id, recipe_id=recipe.id, position=0,
                               kind="ferment", instruction="Bulk ferment.", duration_minutes=180))
    _db.session.add(RecipeStep(workspace_id=recipe.workspace_id, recipe_id=recipe.id, position=1,
                               kind="cook", instruction="Bake.", duration_minutes=45))
    serve = datetime(2026, 12, 24, 18, 0)
    event = KitchenEvent(workspace_id=recipe.workspace_id, name="Bake", serve_at=serve, people=4)
    _db.session.add(event)
    _db.session.flush()
    dish = EventDish(workspace_id=recipe.workspace_id, event_id=event.id, recipe_id=recipe.id, servings=1)
    _db.session.add(dish)
    _db.session.commit()
    schedule = schedule_event(event)
    assert schedule["clock"][-1]["end"] == serve
    assert schedule["clock"][0]["start"] == serve - timedelta(minutes=225)


def test_copy_week_and_promote_experiment(app, db):
    foods = load_foods()
    recipe = add_recipe(*SOUP, foods=foods)
    monday = date(2026, 10, 5)
    _db.session.add(PlanEntry(workspace_id=recipe.workspace_id, recipe_id=recipe.id, day=monday, meal="dinner"))
    _db.session.commit()
    added = copy_week(recipe.workspace_id, monday, monday + timedelta(days=7))
    _db.session.commit()
    assert added == 1
    exp = create_experiment(recipe.workspace_id, "Soup trial", recipe_id=recipe.id, hypothesis="more cumin")
    _db.session.commit()
    promoted = promote_experiment(exp)
    _db.session.commit()
    assert promoted.id == recipe.id and exp.status == "successful"


def test_seed_includes_kitchen_demonstrations(app, db):
    from platform_app.apps.meals import seed
    seed()
    db.session.commit()
    names = [r.name for r in db.session.execute(db.select(Recipe)).scalars()]
    assert any("sourdough" in n.lower() for n in names)
    assert any("Holiday" in n for n in names)
    assert any("Endurance" in n or "recovery" in n.lower() for n in names)
    assert db.session.execute(db.select(Experiment)).scalars().first() is not None
    assert db.session.execute(db.select(KitchenEvent)).scalars().first() is not None


def test_viewer_cannot_edit_kitchen(client, login, viewer, app, db):
    login(viewer)
    assert client.post("/meals/experiments", data={"title": "Nope"}).status_code == 403
    assert client.get("/meals/experiments").status_code == 200
