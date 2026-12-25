"""Meal Planner (meals app).

Plan the week's meals from a recipe library: recipes (meal_recipes) and weekly plan entries
(meal_plan_entries), plus (C8) foods and nutrients from USDA FoodData Central (meal_foods,
meal_nutrients), recipe ingredients in grams, a pantry, week targets for the plan helper and saved
shopping lists. All tables are workspace-scoped. See README.md and docs/specs/c8-meals.md.
"""
from platform_app.core.manifest import AppManifest, NavItem

APP = AppManifest(
    name="meals",
    title="Meal Planner",
    description="Plan the week's meals from a recipe library: recipes, a weekly plan and shopping lists.",
    nav=[NavItem("Meals", "meals.home", login_required=True)],
    home_endpoint="meals.home",
    order=140,
    table_prefix="meal_",
)

MEALS = ("breakfast", "lunch", "dinner", "snack")  # display order (the API default is dinner)
FAKE_NOTE = "Fake example row from flask seed. Replace with real data."
# (name, servings, prep_minutes, tags, ingredients text)
RECIPES = [
    ("Example Lentil Soup (fake)", 4, 45, "soup, vegetarian",
     "2 cups dry lentils\n1 onion\n4 cups vegetable broth\n1 tsp cumin"),
    ("Example Overnight Oats (fake)", 2, 10, "breakfast",
     "1 cup rolled oats\n1 cup milk\n1 tbsp chia seeds\n1 banana"),
    ("Example Sourdough Toast (fake)", 1, 5, "bread",
     "2 slices sourdough\n1 tbsp butter"),
]
# C8: the same recipes as ingredients in grams, from the checked-in FDC fixture (real public
# FoodData Central values). (FDC id, quantity, unit). Chia has no spoon portion in FDC, and the FDC
# "slice" of French bread is 139 g, so those two are in grams (12 g, and two 30 g slices).
SEED_INGREDIENTS = [
    [(172420, 2, "cup"), (170000, 1, "medium"), (171583, 4, "cup"), (170923, 1, "tsp")],
    [(173904, 1, "cup"), (171265, 1, "cup"), (170554, 12, "g"), (173944, 1, "medium")],
    [(172675, 60, "g"), (173410, 1, "tbsp")],
]
SEED_PANTRY = [(170923, 20.0, "Example: a jar of cumin at home (fake)")]
# (recipe index, day offset from Monday, meal)
PLAN = [(1, 0, "breakfast"), (0, 0, "dinner"), (2, 1, "lunch"), (0, 2, "dinner"), (1, 3, "breakfast")]


def seed(today=None):
    """Called by `flask seed` when the app is enabled: example recipes (with ingredients) and a
    plan for the current week in the default workspace, only if it has no recipes yet."""
    from datetime import timedelta

    from platform_app.apps.meals.models.plan_entry import PlanEntry
    from platform_app.apps.meals.models.recipe import Recipe
    from platform_app.core.extensions import db
    from platform_app.core.workspaces import ensure_default_workspace

    ws = ensure_default_workspace()
    if db.session.execute(db.select(Recipe.id).filter_by(workspace_id=ws.id).limit(1)).first():
        return
    recipes = [
        Recipe(workspace_id=ws.id, name=n, servings=s, prep_minutes=m, tags=t,
               instructions=FAKE_NOTE, ingredients=ing)
        for n, s, m, t, ing in RECIPES
    ]
    db.session.add_all(recipes)
    _seed_foods(ws.id, recipes)
    monday = week_start(today)
    from platform_app.apps.meals.seed_kitchen import seed_kitchen
    db.session.flush()
    seed_kitchen(ws.id, monday)
    for idx, offset, meal in PLAN:
        db.session.add(PlanEntry(workspace_id=ws.id, recipe=recipes[idx], day=monday + timedelta(days=offset),
                                 meal=meal, servings=recipes[idx].servings, notes=FAKE_NOTE))


def _seed_foods(workspace_id, recipes):
    """Load the FDC fixture and give the seed recipes ingredients in grams and one pantry row."""
    from pathlib import Path

    from platform_app.apps.meals.fdc import load_fdc_json
    from platform_app.apps.meals.models.food import Food
    from platform_app.apps.meals.models.pantry_item import PantryItem
    from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
    from platform_app.apps.meals.units import UnitError, to_grams
    from platform_app.core.extensions import db

    path = Path(__file__).resolve().parent / "fixtures" / "fdc" / "sr_legacy_foods.json"
    load_fdc_json(path.read_text(encoding="utf-8"), workspace_id)
    foods = {f.fdc_id: f for f in db.session.execute(db.select(Food).filter_by(workspace_id=workspace_id)).scalars()}
    for recipe, rows in zip(recipes, SEED_INGREDIENTS):
        for pos, (fdc_id, qty, unit) in enumerate(rows):
            food = foods.get(fdc_id)
            try:
                grams = to_grams(qty, unit, food.portions) if food is not None else None
            except UnitError:
                grams = None
            if grams:
                recipe.ingredient_rows.append(RecipeIngredient(workspace_id=workspace_id, food=food, grams=grams,
                                                               quantity=qty, unit=unit, position=pos))
    for fdc_id, grams, note in SEED_PANTRY:
        if fdc_id in foods and db.session.execute(db.select(PantryItem.id).filter_by(
                workspace_id=workspace_id, food_id=foods[fdc_id].id)).first() is None:
            db.session.add(PantryItem(workspace_id=workspace_id, food=foods[fdc_id], grams=grams, note=note))


def week_start(day=None):
    """Monday of the week containing `day` (default: today in DISPLAY_TZ)."""
    from datetime import timedelta

    if day is None:
        from flask import current_app

        from platform_app.core.utils import to_local, utcnow
        day = to_local(utcnow(), current_app.config.get("DISPLAY_TZ", "America/Los_Angeles")).date()
    return day - timedelta(days=day.weekday())


def home_summary(user):
    """Card for /home. Imported lazily so package load does not pull the card module."""
    from platform_app.apps.meals.home_card import build_home_card
    return build_home_card(user)
