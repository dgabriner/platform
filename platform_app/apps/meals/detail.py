"""Recipe detail (P4.5): one recipe of the current workspace with parsed ingredients and the
plan entries that use it (week-grid slots). Links out to the home week grid and printable
shopping list. Used by /meals/recipes/<id> and /api/v1/recipes/<id>/detail.

C8 adds the ingredients in grams (`ingredient_rows`) and nutrition from FoodData Central
(`nutrition`, see nutrition.py).
"""
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.nutrition import recipe_nutrition
from platform_app.apps.meals.shopping import parse_ingredients
from platform_app.core.extensions import db


def recipe_detail(recipe) -> dict:
    """Build the detail payload for one recipe already resolved in its workspace."""
    ingredients = parse_ingredients(recipe.ingredients)
    entries = db.session.execute(
        db.select(PlanEntry).where(
            PlanEntry.workspace_id == recipe.workspace_id,
            PlanEntry.recipe_id == recipe.id,
        ).order_by(PlanEntry.day.desc(), PlanEntry.id.desc()).limit(50)
    ).scalars().all()
    return {
        "recipe": recipe,
        "ingredients": ingredients,
        "plan_entries": entries,
        "ingredient_rows": list(recipe.ingredient_rows),
        "nutrition": recipe_nutrition(recipe),
    }
