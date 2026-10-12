"""Nutrition math for the Meal Planner (C8): recipe totals from FoodData Central values.

An ingredient's nutrient amount is grams / 100 x the food's stored FDC amount. Foundation,
SR Legacy and Survey amounts are per 100 g. Branded amounts are per the labeled serving and
are not rescaled, so this scale is exact only for the per 100 g foods. A recipe's
total is the sum over its ingredients; per serving divides by the recipe's servings (1 when
unset). Values are not rounded here (pages and the API round for display), so tests can compare
them with FDC exactly. A nutrient FDC does not list for a food is unknown, not zero: the total
still sums the others, and `missing` names the foods without it.
"""
from platform_app.apps.meals.fdc import ENERGY, TRACKED


def ingredient_nutrients(ing) -> dict:
    per100 = ing.food.per_100g() if ing.food is not None else {}
    return {num: ing.grams / 100.0 * per100[num] for num in TRACKED if num in per100}


def recipe_servings(recipe) -> int:
    return recipe.servings if recipe.servings and recipe.servings > 0 else 1


def recipe_nutrition(recipe) -> dict:
    """{"totals", "per_serving", "grams", "servings", "rows", "missing", "complete"} for one recipe.
    `complete` is True when it has ingredients in grams and every food has an energy value."""
    rows = list(recipe.ingredient_rows)
    totals = {num: 0.0 for num in TRACKED}
    missing = {num: [] for num in TRACKED}
    breakdown = []
    for ing in rows:
        values = ingredient_nutrients(ing)
        for num in TRACKED:
            if num in values:
                totals[num] += values[num]
            else:
                missing[num].append(ing.food.description if ing.food else f"food {ing.food_id}")
        breakdown.append({"ingredient": ing, "values": values})
    servings = recipe_servings(recipe)
    return {
        "totals": totals,
        "per_serving": {num: v / servings for num, v in totals.items()},
        "grams": sum(i.grams for i in rows),
        "servings": servings,
        "rows": breakdown,
        "missing": {num: names for num, names in missing.items() if names},
        "complete": bool(rows) and not missing[ENERGY],
    }


def kcal_per_serving(recipe) -> float | None:
    """Energy per serving, or None when the recipe has no ingredients in grams or a food has no
    energy value (the plan helper skips such recipes)."""
    n = recipe_nutrition(recipe)
    return n["per_serving"][ENERGY] if n["complete"] else None


def eaten_servings(entry) -> float:
    """Servings a plan entry stands for: its own servings, else the recipe's, else 1 (the same
    rule the shopping list scales by)."""
    if entry.servings and entry.servings > 0:
        return float(entry.servings)  # finite-ok: servings is an Integer column
    return float(recipe_servings(entry.recipe))  # finite-ok: servings is an Integer column


def entry_kcal(entry, people: int = 1) -> float | None:
    """Energy one person gets from a plan entry: kcal per serving x servings / people."""
    per = kcal_per_serving(entry.recipe) if entry.recipe is not None else None
    if per is None:
        return None
    return per * eaten_servings(entry) / max(int(people or 1), 1)


def day_totals(entries, days, people: int = 1) -> dict:
    """{day: {"kcal": float, "unknown": [recipe names without energy]}} per person."""
    out = {d: {"kcal": 0.0, "unknown": []} for d in days}
    for e in entries:
        if e.day not in out:
            continue
        k = entry_kcal(e, people)
        if k is None:
            out[e.day]["unknown"].append(e.recipe.name if e.recipe else str(e.recipe_id))
        else:
            out[e.day]["kcal"] += k
    return out
