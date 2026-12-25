"""Recipe and shopping costs from manual purchase prices. Unknown stays unknown."""
from platform_app.apps.meals.models.food_price import FoodPrice
from platform_app.core.extensions import db


def latest_prices(workspace_id: int) -> dict:
    """{food_id: FoodPrice} using the newest purchased_on, then id."""
    rows = db.session.execute(db.select(FoodPrice).where(
        FoodPrice.workspace_id == workspace_id).order_by(
        FoodPrice.food_id, FoodPrice.purchased_on.desc().nullslast(), FoodPrice.id.desc())).scalars().all()
    out = {}
    for row in rows:
        out.setdefault(row.food_id, row)
    return out


def ingredient_cost(grams, price_row) -> float | None:
    if price_row is None or not price_row.package_grams:
        return None
    return grams / price_row.package_grams * price_row.price


def recipe_cost(recipe, prices=None) -> dict:
    prices = latest_prices(recipe.workspace_id) if prices is None else prices
    rows = []
    total = 0.0
    missing = []
    for ing in recipe.ingredient_rows:
        cost = ingredient_cost(ing.grams, prices.get(ing.food_id))
        rows.append({"ingredient": ing, "cost": cost})
        if cost is None:
            missing.append(ing.food.description if ing.food else str(ing.food_id))
        else:
            total += cost
    servings = recipe.servings if recipe.servings and recipe.servings > 0 else 1
    status = "unknown" if not recipe.ingredient_rows or len(missing) == len(list(recipe.ingredient_rows)) else (
        "partial" if missing else "known")
    return {
        "rows": rows,
        "total": None if status == "unknown" else total,
        "per_serving": None if status == "unknown" else total / servings,
        "missing": missing,
        "status": status,
    }


def shopping_cost(items, prices) -> dict:
    total = 0.0
    missing = []
    known = 0
    for item in items:
        food_id = item["food_id"] if isinstance(item, dict) else item.food_id
        grams = item["buy_grams"] if isinstance(item, dict) else item.buy_grams
        name = item["name"] if isinstance(item, dict) else item.name
        cost = ingredient_cost(grams, prices.get(food_id))
        if cost is None:
            missing.append(name)
        else:
            total += cost
            known += 1
    if known == 0:
        status = "unknown"
        amount = None
    elif missing:
        status = "partial"
        amount = total
    else:
        status = "known"
        amount = total
    return {"amount": amount, "status": status, "missing": missing}
