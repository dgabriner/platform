"""Meal Planner pages: recipes and plan entries via HTMX; shopping list for the week.

C8 adds ingredients in grams on the recipe page and the saved shopping list (grams summed across
recipes, minus the pantry, grouped by store section, checked off in the store). Foods and the
pantry live in ui/foods.py, the week plan and plan helper in ui/week.py."""
from datetime import date, timedelta

from flask import Blueprint, redirect, render_template, request, url_for
from sqlalchemy.orm import selectinload

from platform_app.apps.meals import MEALS, week_start
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.apps.meals import shopping as shop_lists
from platform_app.apps.meals.edits import EditError, add_ingredient
from platform_app.apps.meals.models.food import Food
from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
from platform_app.apps.meals.models.shopping_list import ShoppingItem
from platform_app.apps.meals.units import UNITS, format_grams, format_imperial
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.numbers import parse_finite
from platform_app.core.ui import (
    flash_error, flash_ok, form_str, htmx_redirect, optional_float, optional_int, parse_date, require_write,
)
from platform_app.apps.meals.kitchen import save_version
from platform_app.apps.meals.models.recipe_step import STEP_KINDS
from platform_app.core.workspaces import current_workspace_id
from platform_app.apps.meals import export as csv_export
from platform_app.apps.meals.import_recipes import MAX_IMPORT_ROWS, MAX_UPLOAD_BYTES, recipes_importer
from platform_app.core.imports import receive_upload, template_response

bp = Blueprint("meals", __name__, url_prefix="/meals")


@bp.app_template_filter("meal_grams")
def _meal_grams(value):
    return format_grams(value)


@bp.app_template_filter("meal_lb")
def _meal_lb(value):
    return format_imperial(value)


def _recipe_choices():
    rows = db.session.execute(Recipe.scoped().order_by(Recipe.name).limit(200)).scalars().all()
    return [(str(r.id), r.name) for r in rows]


def _parse_recipe():
    name = form_str("name", required=True)
    servings = optional_int("servings")
    prep_minutes = optional_int("prep_minutes")
    tags = form_str("tags")
    instructions = form_str("instructions", max_len=5000)
    ingredients = form_str("ingredients", max_len=5000)
    return dict(name=name, servings=servings, prep_minutes=prep_minutes, tags=tags,
                instructions=instructions, ingredients=ingredients)


def _week_from_request():
    try:
        return week_start(date.fromisoformat(request.args["week"])) if request.args.get("week") else week_start()
    except ValueError:
        return week_start()


@bp.get("/")
@requires_role("viewer")
def home():
    start = _week_from_request()
    days = [start + timedelta(days=i) for i in range(7)]
    entries = db.session.execute(PlanEntry.scoped().options(selectinload(PlanEntry.recipe)).where(
        PlanEntry.day >= days[0], PlanEntry.day <= days[-1]).order_by(PlanEntry.day, PlanEntry.id)).scalars().all()
    grid = {(d, m): [] for d in days for m in MEALS}
    for e in entries:
        grid.setdefault((e.day, e.meal), []).append(e)
    recipes = db.session.execute(Recipe.scoped().order_by(Recipe.name).limit(200)).scalars().all()
    shop = shop_lists.compute_shopping(current_workspace_id(), start)
    return render_template("meals/home.html", days=days, meals=MEALS, grid=grid, recipes=recipes,
                           planned=len(entries), prev_week=(start - timedelta(days=7)).isoformat(),
                           next_week=(start + timedelta(days=7)).isoformat(),
                           can_write=require_write(), recipe_choices=_recipe_choices(),
                           meal_choices=[(m, m.capitalize()) for m in MEALS],
                           shopping=shop, week=start.isoformat(),
                           import_max_kib=MAX_UPLOAD_BYTES // 1024, import_max_rows=MAX_IMPORT_ROWS)


@bp.get("/shopping")
@requires_role("viewer")
def shopping_print():
    """The week's shopping list: the saved list (with check-off) when one was built, else what
    the plan needs now. Printable."""
    start = _week_from_request()
    days = [start + timedelta(days=i) for i in range(7)]
    ws = current_workspace_id()
    computed = shop_lists.compute_shopping(ws, start)
    saved = shop_lists.stored_list(ws, start)
    items = list(saved.items) if saved is not None else computed["items"]
    to_buy = [i for i in items if (i.buy_grams if saved is not None else i["buy_grams"]) > 0.05]
    covered = [i for i in items if (i.buy_grams if saved is not None else i["buy_grams"]) <= 0.05]
    return render_template("meals/shopping.html", days=days, week=start.isoformat(), planned=computed["planned"],
                           saved=saved, stale=shop_lists.is_stale(saved, computed),
                           sections=shop_lists.grouped(to_buy), covered=covered,
                           text_items=computed["text_items"], can_write=require_write(),
                           checked=sum(1 for i in to_buy if saved is not None and i.checked), total=len(to_buy))


@bp.post("/shopping/build")
@requires_role("member")
def shopping_build():
    """Save (or rebuild) the week's shopping list; a rebuilt item keeps its check unless it grew."""
    try:
        start = week_start(date.fromisoformat(request.form.get("week") or ""))
    except ValueError:
        start = week_start()
    sl = shop_lists.build_list(current_workspace_id(), start)
    db.session.commit()
    flash_ok(f"Shopping list saved: {len(sl.items)} item(s) for the week of {start.isoformat()}.")
    return redirect(url_for("meals.shopping_print", week=start.isoformat()))


@bp.post("/shopping/items/<int:item_id>/check")
@requires_role("member")
def shopping_check(item_id):
    item = ShoppingItem.get_scoped_or_404(item_id, f"Shopping item {item_id} not found")
    shop_lists.set_checked(item, request.form.get("checked") == "1")
    db.session.commit()
    week = item.shopping_list.week_start.isoformat()
    if request.headers.get("HX-Request", "").lower() == "true":
        items = [i for i in item.shopping_list.items if i.buy_grams > 0.05]
        checked = sum(1 for i in items if i.checked)
        row = render_template("meals/_shop_item.html", i=item, can_write=True)
        progress = f'<span data-shop-progress id="shop-progress" hx-swap-oob="true">{checked} of {len(items)} checked off</span>'
        return row + progress
    return redirect(url_for("meals.shopping_print", week=week) + f"#item-{item.id}")


@bp.post("/recipes")
@requires_role("member")
def create_recipe():
    try:
        data = _parse_recipe()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals.home"))
    obj = Recipe(**data, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok(f"Added recipe {obj.name}.")
    return htmx_redirect(url_for("meals.home"))


@bp.get("/recipes/<int:item_id>")
@requires_role("viewer")
def recipe_detail_page(item_id):
    """One recipe: fields, ingredients, plan slots, links to week grid and shopping list."""
    from platform_app.apps.meals.detail import recipe_detail
    from platform_app.apps.meals import week_start
    from platform_app.apps.meals.fdc import MICROS, TRACKED
    obj = Recipe.get_scoped_or_404(item_id, f"Recipe {item_id} not found")
    servings = request.args.get("servings")
    try:
        scale = parse_finite(servings, field="servings", allow_negative=False) if servings else None
    except (TypeError, ValueError):
        scale = None
    d = recipe_detail(obj, servings=scale)
    foods = db.session.execute(Food.scoped().order_by(Food.description).limit(500)).scalars().all()
    return render_template("meals/recipe_detail.html", d=d, week=week_start().isoformat(), tracked=TRACKED,
                           micros=MICROS, food_choices=[(str(f.id), f.description) for f in foods], units=UNITS,
                           can_write=require_write(), step_kinds=STEP_KINDS)


@bp.post("/recipes/<int:item_id>/ingredients")
@requires_role("member")
def add_ingredient_row(item_id):
    """Add an ingredient in grams, or as a quantity and unit converted with the food's FDC portions."""
    recipe = Recipe.get_scoped_or_404(item_id, f"Recipe {item_id} not found")
    try:
        grams, quantity = optional_float("grams"), optional_float("quantity")
        save_version(recipe, note="before adding an ingredient")
        ing = add_ingredient(recipe, optional_int("food_id"), grams=grams,
                             quantity=quantity if grams is None else None,
                             unit=form_str("unit", max_len=20), note=form_str("note"))
    except (ValueError, TypeError, EditError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals.recipe_detail_page", item_id=recipe.id))
    db.session.commit()
    flash_ok(f"Added {ing.grams:.0f} g {ing.food.description}.")
    return redirect(url_for("meals.recipe_detail_page", item_id=recipe.id) + "#ingredients")


@bp.post("/recipes/<int:item_id>/ingredients/<int:ing_id>/delete")
@requires_role("member")
def delete_ingredient_row(item_id, ing_id):
    recipe = Recipe.get_scoped_or_404(item_id, f"Recipe {item_id} not found")
    ing = db.session.execute(RecipeIngredient.scoped().where(RecipeIngredient.id == ing_id,
                                                             RecipeIngredient.recipe_id == recipe.id)).scalar()
    if ing is None:
        flash_error(f"Ingredient {ing_id} not found on this recipe.")
    else:
        save_version(recipe, note="before removing an ingredient")
        db.session.delete(ing)
        db.session.commit()
        flash_ok("Removed the ingredient.")
    return redirect(url_for("meals.recipe_detail_page", item_id=recipe.id) + "#ingredients")


@bp.post("/recipes/<int:item_id>/delete")
@requires_role("member")
def delete_recipe(item_id):
    obj = Recipe.get_scoped_or_404(item_id, f"Recipe {item_id} not found")
    name = obj.name
    db.session.delete(obj)
    db.session.commit()
    flash_ok(f"Deleted {name}.")
    if request.headers.get("HX-Request", "").lower() == "true":
        return "", 200
    return redirect(url_for("meals.home"))


@bp.post("/plan-entries")
@requires_role("member")
def create_plan_entry():
    """Add a recipe to a day/slot in the week grid."""
    try:
        recipe_id = optional_int("recipe_id")
        if recipe_id is None:
            raise ValueError("recipe_id is required")
        day = parse_date("day", required=True)
        meal = form_str("meal", required=True)
        if meal not in MEALS:
            raise ValueError("invalid meal")
        servings = optional_int("servings")
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals.home", week=request.form.get("week")))
    recipe = db.session.execute(Recipe.scoped().where(Recipe.id == recipe_id)).scalar()
    if recipe is None:
        flash_error("Recipe not found in this workspace.")
        return redirect(url_for("meals.home"))
    obj = PlanEntry(workspace_id=current_workspace_id(), recipe_id=recipe.id, day=day, meal=meal,
                    servings=servings or recipe.servings)
    db.session.add(obj)
    db.session.commit()
    flash_ok(f"Added {recipe.name} to {day.isoformat()} {meal}.")
    return htmx_redirect(url_for("meals.home", week=week_start(day).isoformat()))


@bp.post("/plan-entries/<int:item_id>/delete")
@requires_role("member")
def delete_plan_entry(item_id):
    obj = PlanEntry.get_scoped_or_404(item_id, f"Plan entry {item_id} not found")
    week = week_start(obj.day).isoformat()
    db.session.delete(obj)
    db.session.commit()
    flash_ok("Removed plan entry.")
    return htmx_redirect(url_for("meals.home", week=week))


@bp.post("/recipes/import")
@requires_role("member")
def import_recipes():
    """Upload a recipe CSV. ``dry_run=1`` previews and does not write."""
    return receive_upload(recipes_importer, redirect_endpoint="meals.home")


@bp.get("/recipes/import/template")
@requires_role("viewer")
def import_recipes_template():
    """CSV header row for the recipe importer."""
    return template_response(recipes_importer)


@bp.get("/recipes/export")
@requires_role("viewer")
def export_csv():
    """Download the recipe library of the current workspace as CSV (any member role)."""
    return csv_export.csv_response()
