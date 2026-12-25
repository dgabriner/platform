"""Recipe intelligence: scaling, baker's percentages, versions, cook steps and notes."""
import json

from platform_app.apps.meals.models.recipe_note import RecipeNote
from platform_app.apps.meals.models.recipe_step import STEP_KINDS, RecipeStep
from platform_app.apps.meals.models.recipe_version import RecipeVersion
from platform_app.apps.meals.nutrition import recipe_servings
from platform_app.core.extensions import db
from platform_app.core.numbers import loads_finite, parse_finite
from platform_app.core.utils import utcnow

FLOUR_WORDS = ("flour",)
WATER_WORDS = ("water",)
SALT_WORDS = ("salt",)
BAKER_ROLES = ("flour", "water", "salt", "preferment", "other")


def is_flour(ing) -> bool:
    if (ing.baker_role or "") == "flour":
        return True
    desc = (ing.food.description if ing.food is not None else "").lower()
    return any(w in desc for w in FLOUR_WORDS)


def is_water(ing) -> bool:
    if (ing.baker_role or "") == "water":
        return True
    desc = (ing.food.description if ing.food is not None else "").lower()
    return any(w in desc for w in WATER_WORDS)


def is_salt(ing) -> bool:
    if (ing.baker_role or "") == "salt":
        return True
    desc = (ing.food.description if ing.food is not None else "").lower()
    return "salt" in desc and "butter" not in desc


def scale_factor(recipe, servings) -> float:
    base = recipe_servings(recipe)
    if servings is None:
        return 1.0
    target = parse_finite(servings, field="servings", allow_negative=False)
    if target <= 0:
        raise ValueError("servings must be more than 0")
    return target / base


def scaled_ingredients(recipe, servings=None) -> list[dict]:
    factor = scale_factor(recipe, servings)
    rows = []
    for ing in recipe.ingredient_rows:
        rows.append({
            "ingredient": ing,
            "grams": ing.grams * factor,
            "quantity": (ing.quantity * factor) if ing.quantity is not None else None,
            "unit": ing.unit,
            "group_id": ing.group_id,
            "baker_role": ing.baker_role,
        })
    return rows


def bakers_formula(recipe) -> dict | None:
    """Baker's percentages against total flour grams. None when the recipe has no flour."""
    flour = sum(ing.grams for ing in recipe.ingredient_rows if is_flour(ing))
    if flour <= 0:
        return None
    water = sum(ing.grams for ing in recipe.ingredient_rows if is_water(ing))
    salt = sum(ing.grams for ing in recipe.ingredient_rows if is_salt(ing))
    rows = []
    for ing in recipe.ingredient_rows:
        rows.append({
            "ingredient": ing,
            "grams": ing.grams,
            "percent": ing.grams / flour * 100.0,
            "role": ing.baker_role or ("flour" if is_flour(ing) else "water" if is_water(ing)
                                       else "salt" if is_salt(ing) else "other"),
        })
    return {
        "flour_grams": flour,
        "hydration": (water / flour * 100.0) if water else None,
        "salt_percent": (salt / flour * 100.0) if salt else None,
        "rows": rows,
    }


def snapshot_payload(recipe) -> dict:
    return {
        "name": recipe.name,
        "servings": recipe.servings,
        "prep_minutes": recipe.prep_minutes,
        "cook_minutes": recipe.cook_minutes,
        "rest_minutes": recipe.rest_minutes,
        "ferment_minutes": recipe.ferment_minutes,
        "yield_amount": recipe.yield_amount,
        "yield_unit": recipe.yield_unit,
        "tags": recipe.tags,
        "instructions": recipe.instructions,
        "notes": recipe.notes,
        "ingredients": [
            {"food_id": i.food_id, "food": i.food.description if i.food else None,
             "grams": i.grams, "quantity": i.quantity, "unit": i.unit, "note": i.note,
             "baker_role": i.baker_role, "group_id": i.group_id}
            for i in recipe.ingredient_rows
        ],
        "steps": [
            {"position": s.position, "kind": s.kind, "instruction": s.instruction,
             "duration_minutes": s.duration_minutes}
            for s in recipe.steps
        ],
    }


def save_version(recipe, note=None) -> RecipeVersion:
    """Store the current formula as the recipe's current version number, then bump version."""
    current = recipe.version or 1
    existing = db.session.execute(db.select(RecipeVersion).filter_by(
        recipe_id=recipe.id, version=current, workspace_id=recipe.workspace_id)).scalar()
    payload = json.dumps(snapshot_payload(recipe), sort_keys=True)
    if existing is None:
        existing = RecipeVersion(workspace_id=recipe.workspace_id, recipe_id=recipe.id,
                                 version=current, snapshot=payload, note=(note or None))
        db.session.add(existing)
    else:
        existing.snapshot = payload
        if note:
            existing.note = note[:300]
    recipe.version = current + 1
    recipe.updated_at = utcnow()
    return existing


def version_snapshot(row) -> dict:
    return loads_finite(row.snapshot)


def compare_versions(older: dict, newer: dict) -> list[str]:
    """Human-readable differences between two snapshots."""
    lines = []
    if older.get("servings") != newer.get("servings"):
        lines.append(f"servings {older.get('servings')} -> {newer.get('servings')}")
    old_ings = {(i.get("food_id"), i.get("food")): i for i in older.get("ingredients") or []}
    new_ings = {(i.get("food_id"), i.get("food")): i for i in newer.get("ingredients") or []}
    for key, ing in new_ings.items():
        prev = old_ings.get(key)
        if prev is None:
            lines.append(f"added {ing.get('food')} ({ing.get('grams')} g)")
        elif prev.get("grams") != ing.get("grams"):
            lines.append(f"{ing.get('food')}: {prev.get('grams')} g -> {ing.get('grams')} g")
    for key, ing in old_ings.items():
        if key not in new_ings:
            lines.append(f"removed {ing.get('food')}")
    if (older.get("instructions") or "") != (newer.get("instructions") or ""):
        lines.append("instructions changed")
    return lines


def cook_steps(recipe) -> list[dict]:
    """Structured steps, or instruction lines when a recipe has no steps yet."""
    if recipe.steps:
        return [{
            "id": s.id, "position": s.position, "kind": s.kind, "instruction": s.instruction,
            "duration_minutes": s.duration_minutes, "temperature_c": s.temperature_c,
            "equipment": s.equipment,
        } for s in recipe.steps]
    lines = [ln.strip() for ln in (recipe.instructions or "").splitlines() if ln.strip()]
    return [{"id": None, "position": i, "kind": "prep", "instruction": line,
             "duration_minutes": None, "temperature_c": None, "equipment": None}
            for i, line in enumerate(lines)]


def add_step(recipe, instruction, *, kind="prep", duration_minutes=None, temperature_c=None,
             equipment=None) -> RecipeStep:
    text = (instruction or "").strip()
    if not text:
        raise ValueError("step instruction is required")
    kind = (kind or "prep").strip().lower()
    if kind not in STEP_KINDS:
        raise ValueError(f"step kind must be one of: {', '.join(STEP_KINDS)}")
    duration = None
    if duration_minutes not in (None, ""):
        duration = int(parse_finite(duration_minutes, field="duration_minutes", allow_negative=False))
    temp = None
    if temperature_c not in (None, ""):
        temp = parse_finite(temperature_c, field="temperature_c")
    step = RecipeStep(workspace_id=recipe.workspace_id, recipe_id=recipe.id, kind=kind,
                      instruction=text[:4000], duration_minutes=duration, temperature_c=temp,
                      equipment=(equipment or None) and str(equipment).strip()[:200],
                      position=len(recipe.steps))
    recipe.steps.append(step)
    return step


def add_note(recipe, body, *, rating=None, result=None, cooked_on=None) -> RecipeNote:
    text = (body or "").strip()
    if not text:
        raise ValueError("note is required")
    stars = None
    if rating not in (None, ""):
        stars = int(parse_finite(rating, field="rating", allow_negative=False))
        if not 1 <= stars <= 5:
            raise ValueError("rating must be 1 to 5")
    note = RecipeNote(workspace_id=recipe.workspace_id, recipe_id=recipe.id, body=text[:4000],
                      rating=stars, result=(result or None) and str(result).strip()[:40],
                      cooked_on=cooked_on, version=recipe.version)
    db.session.add(note)
    if stars is not None:
        recipe.rating = stars
    return note


def safe_http_url(url: str | None) -> str | None:
    text = (url or "").strip()
    if text.startswith("http://") or text.startswith("https://"):
        return text
    return None
