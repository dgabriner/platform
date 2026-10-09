"""Shared helpers for the C8 tests: fixture paths, loading the FDC fixture, test recipes."""
import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "fdc"
FOODS_FILE = FIXTURES / "sr_legacy_foods.json"

LENTILS, ONION, BROTH, CUMIN = 172420, 170000, 171583, 170923
OATS, MILK, CHIA, BANANA = 173904, 171265, 170554, 173944
BREAD, BUTTER, PEANUT_BUTTER, CHICKEN, RICE, BROCCOLI = 172675, 173410, 172470, 171077, 169756, 170379
EGG, SPINACH, PASTA, TOMATO, CHEDDAR, OLIVE_OIL, APPLE, YOGURT = 171287, 168462, 169736, 170457, 173414, 171413, 171688, 170903


def fixture_text(name="sr_legacy_foods.json") -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def fdc_per_100g() -> dict:
    """{fdcId: {nutrient number: amount}} read straight from the fixture JSON (not the app)."""
    out = {}
    for f in json.loads(fixture_text()):
        out[f["fdcId"]] = {n["nutrient"]["number"]: n["amount"] for n in f["foodNutrients"]}
    return out


def load_foods(workspace_id=None):
    """Load the fixture into the workspace; {fdcId: Food}."""
    from platform_app.apps.meals.fdc import load_fdc_json
    from platform_app.apps.meals.models.food import Food
    from platform_app.core.extensions import db
    from platform_app.core.workspaces import ensure_default_workspace
    ws = workspace_id or ensure_default_workspace().id
    load_fdc_json(fixture_text(), ws)
    return {f.fdc_id: f for f in db.session.execute(db.select(Food).filter_by(workspace_id=ws)).scalars()}


def add_recipe(name, servings, rows, tags=None, workspace_id=None, foods=None):
    """A recipe with ingredients given as (fdcId, quantity, unit); grams via units.to_grams."""
    from platform_app.apps.meals.models.recipe import Recipe
    from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
    from platform_app.apps.meals.units import to_grams
    from platform_app.core.extensions import db
    from platform_app.core.workspaces import ensure_default_workspace
    ws = workspace_id or ensure_default_workspace().id
    foods = foods or load_foods(ws)
    r = Recipe(workspace_id=ws, name=name, servings=servings, tags=tags)
    db.session.add(r)
    for pos, (fdc_id, qty, unit) in enumerate(rows):
        f = foods[fdc_id]
        r.ingredient_rows.append(RecipeIngredient(workspace_id=ws, food=f, grams=to_grams(qty, unit, f.portions),
                                                  quantity=qty, unit=unit, position=pos))
    db.session.commit()
    return r


SOUP = ("Test lentil soup", 4, [(LENTILS, 2, "cup"), (ONION, 1, "medium"), (BROTH, 4, "cup"), (CUMIN, 1, "tsp")])
OATS_RECIPE = ("Test overnight oats", 2, [(OATS, 1, "cup"), (MILK, 1, "cup"), (CHIA, 1, "oz"), (BANANA, 1, "medium")])
TOAST = ("Test sourdough toast", 1, [(BREAD, 60, "g"), (BUTTER, 1, "tbsp")])
SALMON, POTATO = 175167, 170026

# A small week library for the plan helper (kcal per serving in comments, from the fixture).
LIBRARY = [
    ("Test overnight oats", 2, [(OATS, 1, "cup"), (MILK, 1, "cup"), (CHIA, 1, "oz"), (BANANA, 1, "medium")],
     "breakfast"),                                                                       # 349.3
    ("Test peanut butter toast", 1, [(BREAD, 60, "g"), (PEANUT_BUTTER, 2, "tbsp")], "breakfast"),     # 354.6
    ("Test egg and spinach scramble", 1, [(EGG, 2, "large"), (SPINACH, 1, "cup"), (BUTTER, 1, "tbsp")],
     "breakfast"),                                                                       # 251.7
    ("Test yogurt and apple", 1, [(YOGURT, 200, "g"), (APPLE, 1, "medium")], "breakfast"),  # 240.6
    ("Test lentil soup", 4, [(LENTILS, 2, "cup"), (ONION, 1, "medium"), (BROTH, 4, "cup"), (CUMIN, 1, "tsp")],
     "soup, lunch"),                                                                     # 361.9
    ("Test chicken rice bowl", 1, [(CHICKEN, 150, "g"), (RICE, 75, "g"), (BROCCOLI, 1, "cup"),
                                   (OLIVE_OIL, 1, "tbsp")], "lunch, dinner"),            # 603.0
    ("Test pasta with tomato", 1, [(PASTA, 100, "g"), (TOMATO, 2, "medium"), (OLIVE_OIL, 1, "tbsp"),
                                   (CHEDDAR, 28, "g")], "dinner"),                        # 647.4
    ("Test salmon and potatoes", 1, [(SALMON, 150, "g"), (POTATO, 1, "medium"), (BROCCOLI, 1, "cup")],
     "dinner"),                                                                          # 506.0
]


def add_library(workspace_id=None):
    foods = load_foods(workspace_id)
    return [add_recipe(n, s, rows, tags=t, workspace_id=workspace_id, foods=foods) for n, s, rows, t in LIBRARY]
