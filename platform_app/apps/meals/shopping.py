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
            scale = float(entry.servings) / float(recipe.servings)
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
