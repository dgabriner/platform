"""Shopping list: aggregate recipe ingredients for a week's plan entries."""
from collections import OrderedDict


def parse_ingredients(text: str | None) -> list[str]:
    """Split ingredients text into non-empty stripped lines."""
    if not text:
        return []
    return [line.strip() for line in text.splitlines() if line.strip()]


def shopping_list(entries) -> list[dict]:
    """Aggregate ingredients from plan entries' recipes, scaled by servings when possible.

    Each recipe.ingredients line is one item. When both the plan entry and the recipe have
    servings, the line is listed once per (scaled) recipe occurrence with a note of the
    servings multiplier. Identical lines are merged with a count.
    """
    counts: OrderedDict[str, float] = OrderedDict()
    notes: dict[str, list[str]] = {}
    for entry in entries:
        recipe = entry.recipe
        if recipe is None:
            continue
        items = parse_ingredients(recipe.ingredients)
        if not items:
            continue
        scale = 1.0
        if entry.servings and recipe.servings and recipe.servings > 0:
            scale = float(entry.servings) / float(recipe.servings)  # finite-ok: servings are Integer columns
        label_scale = f"x{scale:g}" if scale != 1.0 else None
        for item in items:
            counts[item] = counts.get(item, 0) + scale
            if label_scale:
                notes.setdefault(item, []).append(f"{recipe.name} {label_scale}")
            else:
                notes.setdefault(item, []).append(recipe.name)
    out = []
    for item, qty in counts.items():
        out.append({
            "item": item,
            "quantity": round(qty, 2) if qty != int(qty) else int(qty),
            "from": sorted(set(notes.get(item, []))),
        })
    return out


# --- C8: shopping list in grams from structured ingredients, minus the pantry ---------------

def week_entries(workspace_id: int, week_start):
    """Plan entries of the workspace in the week starting `week_start` (a Monday)."""
    from datetime import timedelta

    from sqlalchemy.orm import selectinload

    from platform_app.apps.meals.models.food import Food
    from platform_app.apps.meals.models.plan_entry import PlanEntry
    from platform_app.apps.meals.models.recipe import Recipe
    from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
    from platform_app.core.extensions import db
    return db.session.execute(db.select(PlanEntry).options(
        selectinload(PlanEntry.recipe).selectinload(Recipe.ingredient_rows)
        .selectinload(RecipeIngredient.food).selectinload(Food.nutrients)
    ).filter(
        PlanEntry.workspace_id == workspace_id, PlanEntry.day >= week_start,
        PlanEntry.day <= week_start + timedelta(days=6)).order_by(PlanEntry.day, PlanEntry.id)).scalars().all()


def compute_shopping(workspace_id: int, week_start) -> dict:
    """The week's shopping list. For each plan entry, each ingredient's grams are scaled by the
    entry's servings over the recipe's servings (the same rule as `shopping_list`) and summed
    per food across recipes. Pantry grams are subtracted (never below zero). Recipes without
    ingredients in grams fall back to their free-text lines (`text_items`).

    Returns {"items": [{"food_id", "name", "store_section", "needed_grams", "pantry_grams",
    "buy_grams", "from"}], "text_items": [...], "planned": n}, items in store section order."""
    from platform_app.apps.meals.models.food import STORE_SECTIONS
    from platform_app.apps.meals.models.pantry_item import PantryItem
    from platform_app.apps.meals.nutrition import eaten_servings, recipe_servings
    from platform_app.core.extensions import db

    entries = week_entries(workspace_id, week_start)
    needed: OrderedDict[int, dict] = OrderedDict()
    text_entries = []
    for entry in entries:
        recipe = entry.recipe
        rows = list(recipe.ingredient_rows) if recipe is not None else []
        if not rows:
            text_entries.append(entry)
            continue
        scale = eaten_servings(entry) / recipe_servings(recipe)
        for ing in rows:
            item = needed.setdefault(ing.food_id, {
                "food_id": ing.food_id, "name": ing.food.description,
                "store_section": ing.food.store_section, "needed_grams": 0.0, "from": set()})
            item["needed_grams"] += ing.grams * scale
            item["from"].add(recipe.name)
    pantry = {p.food_id: p.grams for p in db.session.execute(
        db.select(PantryItem).filter(PantryItem.workspace_id == workspace_id,
                                     PantryItem.food_id.in_(list(needed) or [0]))).scalars()}
    items = []
    for item in needed.values():
        have = min(max(pantry.get(item["food_id"], 0.0), 0.0), item["needed_grams"])
        items.append({**item, "pantry_grams": have, "buy_grams": item["needed_grams"] - have,
                      "from": sorted(item["from"])})
    order = {s: i for i, s in enumerate(STORE_SECTIONS)}
    items.sort(key=lambda i: (order.get(i["store_section"], len(order)), i["name"].lower()))
    from platform_app.apps.meals.costs import ingredient_cost, latest_prices
    prices = latest_prices(workspace_id)
    for item in items:
        price = prices.get(item["food_id"])
        item["package_grams"] = price.package_grams if price is not None else None
        item["estimated_price"] = ingredient_cost(item["buy_grams"], price)
        item["store_name"] = price.store_name if price is not None else None
    return {"items": items, "text_items": shopping_list(text_entries), "planned": len(entries)}


def stored_list(workspace_id: int, week_start):
    from platform_app.apps.meals.models.shopping_list import ShoppingList
    from platform_app.core.extensions import db
    return db.session.execute(db.select(ShoppingList).filter_by(
        workspace_id=workspace_id, week_start=week_start)).scalar()


def _amounts(items) -> dict:
    return {i["food_id"] if isinstance(i, dict) else i.food_id:
            round(i["buy_grams"] if isinstance(i, dict) else i.buy_grams, 1) for i in items}


def is_stale(stored, computed: dict) -> bool:
    """True when the plan or pantry changed since the saved list was built."""
    return stored is not None and _amounts(stored.items) != _amounts(computed["items"])


def build_list(workspace_id: int, week_start):
    """Save (or rebuild) the week's shopping list from `compute_shopping`. A rebuilt item keeps
    its check when the amount to buy did not grow. The caller commits."""
    from platform_app.apps.meals.models.shopping_list import ShoppingItem, ShoppingList
    from platform_app.core.extensions import db
    from platform_app.core.utils import utcnow

    computed = compute_shopping(workspace_id, week_start)
    sl = stored_list(workspace_id, week_start)
    if sl is None:
        sl = ShoppingList(workspace_id=workspace_id, week_start=week_start)
        db.session.add(sl)
    old = {i.food_id: (i.checked, i.buy_grams, i.checked_at) for i in sl.items}
    sl.items.clear()
    db.session.flush()
    for pos, item in enumerate(computed["items"]):
        was_checked, was_buy, checked_at = old.get(item["food_id"], (False, 0.0, None))
        keep = was_checked and item["buy_grams"] <= was_buy + 1e-6
        sl.items.append(ShoppingItem(
            workspace_id=workspace_id, food_id=item["food_id"], name=item["name"][:300],
            store_section=item["store_section"], needed_grams=item["needed_grams"],
            pantry_grams=item["pantry_grams"], buy_grams=item["buy_grams"], position=pos,
            checked=keep, checked_at=checked_at if keep else None,
            package_grams=item.get("package_grams"), estimated_price=item.get("estimated_price"),
            store_name=item.get("store_name")))
    sl.built_at = utcnow()
    return sl


def set_checked(item, checked: bool):
    """Check an item off (or back on). The caller commits."""
    from platform_app.core.utils import utcnow
    item.checked = bool(checked)
    item.checked_at = utcnow() if item.checked else None
    return item


def grouped(items) -> list:
    """[(store section, [items])] in store order; items are dicts or ShoppingItem rows."""
    out: OrderedDict[str, list] = OrderedDict()
    for i in items:
        section = i["store_section"] if isinstance(i, dict) else i.store_section
        out.setdefault(section, []).append(i)
    return list(out.items())
