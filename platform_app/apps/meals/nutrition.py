"""Nutrition math for the Meal Planner (C8): recipe totals from FoodData Central values.

An ingredient's nutrient amount is grams / 100 x the food's stored FDC amount. Foundation,
SR Legacy and Survey amounts are per 100 g. Branded amounts are per the labeled serving and
are not rescaled, so this scale is exact only for the per 100 g foods. A recipe's
total is the sum over its ingredients; per serving divides by the recipe's servings (1 when
unset). Values are not rounded here (pages and the API round for display), so tests can compare
them with FDC exactly. A nutrient FDC does not list for a food is unknown, not zero: the total
still sums the others, and `missing` names the foods without it.
"""
from platform_app.apps.meals.fdc import ENERGY, MICROS, TRACKED


def ingredient_nutrients(ing, tracked=None) -> dict:
    tracked = TRACKED if tracked is None else tracked
    per100 = ing.food.per_100g() if ing.food is not None else {}
    return {num: ing.grams / 100.0 * per100[num] for num in tracked if num in per100}


def nutrient_status(totals_missing, rows) -> dict:
    """{number: "known" | "partial" | "unknown"} for display. Unknown is never shown as zero."""
    out = {}
    for num, names in totals_missing.items():
        if not rows:
            out[num] = "unknown"
        elif not names:
            out[num] = "known"
        elif len(names) >= len(rows):
            out[num] = "unknown"
        else:
            out[num] = "partial"
    return out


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
        "status": nutrient_status(missing, rows),
        "micros": _micros_for(rows, servings),
    }


def _micros_for(rows, servings) -> dict:
    totals = {num: 0.0 for num in MICROS}
    missing = {num: [] for num in MICROS}
    known_any = {num: False for num in MICROS}
    for ing in rows:
        values = ingredient_nutrients(ing, MICROS)
        for num in MICROS:
            if num in values:
                totals[num] += values[num]
                known_any[num] = True
            else:
                missing[num].append(ing.food.description if ing.food else f"food {ing.food_id}")
    status = {}
    for num in MICROS:
        if not rows or not known_any[num]:
            status[num] = "unknown"
        elif missing[num]:
            status[num] = "partial"
        else:
            status[num] = "known"
    return {
        "totals": totals,
        "per_serving": {num: v / servings for num, v in totals.items()},
        "missing": {num: names for num, names in missing.items() if names},
        "status": status,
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


PLAN_NUTRIENTS = ("208", "203", "205", "204", "291", "307")


def entry_nutrients(entry, people: int = 1) -> dict | None:
    """Per-person nutrients for a plan entry, or None when energy is incomplete."""
    if entry.recipe is None:
        return None
    n = recipe_nutrition(entry.recipe)
    if not n["complete"]:
        return None
    factor = eaten_servings(entry) / max(int(people or 1), 1)
    values = {}
    status = {}
    for num in PLAN_NUTRIENTS:
        st = n["status"].get(num, "unknown")
        status[num] = st
        values[num] = None if st == "unknown" else n["per_serving"][num] * factor
    return {"values": values, "status": status, "name": entry.recipe.name}


def day_nutrient_totals(entries, days, people: int = 1) -> dict:
    """Per day and nutrient: known sum, unknown recipe names, and completeness.

    A nutrient stays unknown when every contributing meal lacks it. Partial days keep the
    known sum and name the foods or recipes that had no value.
    """
    out = {}
    for d in days:
        out[d] = {num: {"amount": None, "unknown": [], "status": "unknown"} for num in PLAN_NUTRIENTS}
        out[d]["unknown_meals"] = []
    for e in entries:
        if e.day not in out:
            continue
        row = entry_nutrients(e, people)
        if row is None:
            name = e.recipe.name if e.recipe else str(e.recipe_id)
            out[e.day]["unknown_meals"].append(name)
            for num in PLAN_NUTRIENTS:
                out[e.day][num]["unknown"].append(name)
            continue
        for num in PLAN_NUTRIENTS:
            cell = out[e.day][num]
            if row["values"][num] is None:
                cell["unknown"].append(row["name"])
            else:
                cell["amount"] = (cell["amount"] or 0.0) + row["values"][num]
                if row["status"][num] == "partial":
                    cell["unknown"].append(row["name"])
    for d in days:
        for num in PLAN_NUTRIENTS:
            cell = out[d][num]
            if cell["amount"] is None:
                cell["status"] = "unknown"
            elif cell["unknown"]:
                cell["status"] = "partial"
            else:
                cell["status"] = "known"
    return out


def week_nutrient_totals(day_rows) -> dict:
    """Sum known day amounts. A nutrient with any unknown day is partial or unknown."""
    out = {num: {"amount": None, "status": "unknown", "unknown_days": 0} for num in PLAN_NUTRIENTS}
    days = list(day_rows)
    for num in PLAN_NUTRIENTS:
        known = []
        unknown_days = 0
        partial = False
        for d in days:
            cell = day_rows[d][num]
            if cell["status"] == "unknown":
                unknown_days += 1
            else:
                known.append(cell["amount"] or 0.0)
                if cell["status"] == "partial":
                    partial = True
        if not known:
            out[num] = {"amount": None, "status": "unknown", "unknown_days": unknown_days}
        else:
            status = "partial" if unknown_days or partial else "known"
            out[num] = {"amount": sum(known), "status": status, "unknown_days": unknown_days}
    return out
