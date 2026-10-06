"""Meal Planner (meals app).

Plan the week's meals from a recipe library. The shell has two workspace-scoped tables: recipes
(meal_recipes) and weekly plan entries (meal_plan_entries, each pointing at a recipe of the same
workspace). Nutrition from USDA FoodData Central comes later. See README.md.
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
    monday = week_start(today)
    for idx, offset, meal in PLAN:
        db.session.add(PlanEntry(workspace_id=ws.id, recipe=recipes[idx], day=monday + timedelta(days=offset),
                                 meal=meal, servings=recipes[idx].servings, notes=FAKE_NOTE))


def week_start(day=None):
    """Monday of the week containing `day` (default: today in DISPLAY_TZ)."""
    from datetime import timedelta

    if day is None:
        from flask import current_app

        from platform_app.core.utils import to_local, utcnow
        day = to_local(utcnow(), current_app.config.get("DISPLAY_TZ", "America/Los_Angeles")).date()
    return day - timedelta(days=day.weekday())
