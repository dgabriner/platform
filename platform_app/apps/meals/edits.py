"""C8 writes shared by the pages and the API: ingredients and pantry amounts converted to grams
at the edge, the food delete guard, and the week targets. Each checks that referenced rows are
in the current workspace. Callers commit."""
from platform_app.apps.meals.models.food import STORE_SECTIONS, Food
from platform_app.apps.meals.models.meal_plan import MealPlan
from platform_app.apps.meals.models.pantry_item import PantryItem
from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
from platform_app.apps.meals.units import UnitError, normalize_unit, to_grams
from platform_app.core.extensions import db
from platform_app.core.numbers import parse_finite
from platform_app.core.workspaces import current_workspace_id

MAX_GRAMS = 100_000.0     # 100 kg: the most one ingredient or pantry row can hold


class EditError(ValueError):
    """A user-facing reason the write was refused (422 on the API, a flash on pages)."""


class InUse(EditError):
    """The row is still used (409 on the API)."""


def scoped_food(food_id) -> Food:
    food = db.session.execute(Food.scoped().where(Food.id == food_id)).scalar() if food_id is not None else None
    if food is None:
        raise EditError(f"food {food_id} not found in this workspace")
    return food


def amount_in_grams(food, grams=None, quantity=None, unit=None, allow_zero=False):
    """(grams, quantity, unit) from either grams or a quantity with a unit (converted with the
    food's FDC portions). Raises EditError."""
    try:
        if grams is not None:
            g = parse_finite(grams, field="grams")
            if g < 0 if allow_zero else g <= 0:
                raise EditError("grams must be more than 0" if not allow_zero else "grams cannot be negative")
            q = parse_finite(quantity, field="quantity") if quantity is not None else g
            u = normalize_unit(unit) if quantity is not None else "g"
        elif quantity is not None:
            g = to_grams(quantity, unit, food.portions)
            q, u = parse_finite(quantity, field="quantity"), normalize_unit(unit)
        else:
            raise EditError("give grams, or a quantity and a unit")
    except UnitError as exc:
        raise EditError(str(exc)) from None
    except (TypeError, ValueError) as exc:
        raise EditError(str(exc) or "amount must be a number") from None
    if g > MAX_GRAMS:
        raise EditError(f"{g:.0f} g is more than the {MAX_GRAMS:.0f} g limit")
    return g, q, (u or "g")[:20]


def add_ingredient(recipe, food_id, *, grams=None, quantity=None, unit=None, note=None) -> RecipeIngredient:
    food = scoped_food(food_id)
    g, q, u = amount_in_grams(food, grams, quantity, unit)
    position = len(recipe.ingredient_rows)
    ing = RecipeIngredient(workspace_id=recipe.workspace_id, food=food, grams=g, quantity=q, unit=u,
                           note=(note or None) and str(note).strip()[:200] or None, position=position)
    recipe.ingredient_rows.append(ing)
    return ing


PANTRY_LOCATIONS = ("pantry", "fridge", "freezer")


def upsert_pantry(food_id, *, grams=None, quantity=None, unit=None, note=None,
                  location=None, purchased_on=None, expires_on=None, leftover=None):
    """Set how much of a food is at home (replaces the stored amount). (row, created)."""
    food = scoped_food(food_id)
    g, _q, _u = amount_in_grams(food, grams, quantity, unit, allow_zero=True)
    row = db.session.execute(PantryItem.scoped().where(PantryItem.food_id == food.id)).scalar()
    created = row is None
    if created:
        row = PantryItem(workspace_id=current_workspace_id(), food=food, grams=g)
        db.session.add(row)
    row.grams = g
    if note is not None:
        row.note = str(note).strip()[:200] or None
    if location:
        loc = str(location).strip().lower()
        if loc not in PANTRY_LOCATIONS:
            raise EditError(f"location must be one of: {', '.join(PANTRY_LOCATIONS)}")
        row.location = loc
    if purchased_on is not None:
        row.purchased_on = purchased_on
    if expires_on is not None:
        row.expires_on = expires_on
    if leftover is not None:
        row.leftover = bool(leftover)
    return row, created


def set_section(food, section):
    if section not in STORE_SECTIONS:
        raise EditError(f"store section must be one of: {', '.join(STORE_SECTIONS)}")
    food.store_section = section


def delete_food(food):
    used = db.session.execute(db.select(db.func.count(RecipeIngredient.id))
                              .where(RecipeIngredient.food_id == food.id)).scalar()
    if used:
        raise InUse(f"{food.description} is used by {used} recipe ingredient(s); remove those first")
    db.session.delete(food)


def targets_for(workspace_id, week_start):
    return db.session.execute(db.select(MealPlan).filter_by(workspace_id=workspace_id,
                                                            week_start=week_start)).scalar()


def save_targets(workspace_id, week_start, c) -> MealPlan:
    """Store the plan helper's constraints for the week (one row per week)."""
    mp = targets_for(workspace_id, week_start)
    if mp is None:
        mp = MealPlan(workspace_id=workspace_id, week_start=week_start)
        db.session.add(mp)
    mp.kcal_min, mp.kcal_max, mp.people = c.kcal_min, c.kcal_max, c.people
    mp.exclusions = ", ".join(c.exclusions)[:500] or None
    mp.meals = ", ".join(c.meals)
    return mp


def parse_exclusions(text) -> tuple:
    if isinstance(text, (list, tuple)):
        words = text
    else:
        words = str(text or "").replace(";", ",").replace("\n", ",").split(",")
    words = [str(w).strip().lower()[:40] for w in words if str(w).strip()]
    if len(words) > 30:
        raise EditError("at most 30 exclusion words")
    return tuple(words)
