"""Recipe detail (P4.5): one recipe of the current workspace with parsed ingredients and the
plan entries that use it (week-grid slots). Links out to the home week grid and printable
shopping list. Used by /meals/recipes/<id> and /api/v1/recipes/<id>/detail.

C8 adds the ingredients in grams (`ingredient_rows`) and nutrition from FoodData Central
(`nutrition`, see nutrition.py).
"""
from platform_app.apps.meals.costs import recipe_cost
from platform_app.apps.meals.kitchen import bakers_formula, cook_steps, safe_http_url, scaled_ingredients
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.nutrition import recipe_nutrition
from platform_app.apps.meals.shopping import parse_ingredients
from platform_app.core.extensions import db


def recipe_detail(recipe, servings=None) -> dict:
    """Build the detail payload for one recipe already resolved in its workspace."""
    ingredients = parse_ingredients(recipe.ingredients)
    entries = db.session.execute(
        db.select(PlanEntry).where(
            PlanEntry.workspace_id == recipe.workspace_id,
            PlanEntry.recipe_id == recipe.id,
        ).order_by(PlanEntry.day.desc(), PlanEntry.id.desc()).limit(50)
    ).scalars().all()
    scale_to = servings if servings else recipe.servings
    return {
        "recipe": recipe,
        "ingredients": ingredients,
        "plan_entries": entries,
        "ingredient_rows": list(recipe.ingredient_rows),
        "nutrition": recipe_nutrition(recipe),
        "scaled": scaled_ingredients(recipe, scale_to),
        "scale_servings": scale_to,
        "bakers": bakers_formula(recipe),
        "steps": cook_steps(recipe),
        "cost": recipe_cost(recipe),
        "source_url": safe_http_url(recipe.source_url),
        "groups": list(recipe.ingredient_groups),
        "versions": list(recipe.versions),
        "notes": list(recipe.cook_notes),
        "substitutions": list(recipe.substitutions),
    }
