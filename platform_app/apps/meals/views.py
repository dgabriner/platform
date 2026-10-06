"""Meal Planner pages: recipes and plan entries via HTMX; shopping list for the week."""
from datetime import date, timedelta

from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.apps.meals import MEALS, week_start
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.apps.meals.shopping import shopping_list
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    flash_error, flash_ok, form_str, htmx_redirect, optional_int, parse_date, require_write,
)
from platform_app.core.workspaces import current_workspace_id
from platform_app.apps.meals import export as csv_export

bp = Blueprint("meals", __name__, url_prefix="/meals")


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
    entries = db.session.execute(PlanEntry.scoped().where(PlanEntry.day >= days[0], PlanEntry.day <= days[-1])
                                 .order_by(PlanEntry.day, PlanEntry.id)).scalars().all()
    grid = {(d, m): [] for d in days for m in MEALS}
    for e in entries:
        grid.setdefault((e.day, e.meal), []).append(e)
    recipes = db.session.execute(Recipe.scoped().order_by(Recipe.name).limit(200)).scalars().all()
    shop = shopping_list(entries)
    return render_template("meals/home.html", days=days, meals=MEALS, grid=grid, recipes=recipes,
                           planned=len(entries), prev_week=(start - timedelta(days=7)).isoformat(),
                           next_week=(start + timedelta(days=7)).isoformat(),
                           can_write=require_write(), recipe_choices=_recipe_choices(),
                           meal_choices=[(m, m.capitalize()) for m in MEALS],
                           shopping=shop, week=start.isoformat())


@bp.get("/shopping")
@requires_role("viewer")
def shopping_print():
    """Printable shopping list for the selected week (aggregated from planned recipes)."""
    start = _week_from_request()
    days = [start + timedelta(days=i) for i in range(7)]
    entries = db.session.execute(PlanEntry.scoped().where(PlanEntry.day >= days[0], PlanEntry.day <= days[-1])
                                 .order_by(PlanEntry.day, PlanEntry.id)).scalars().all()
    return render_template("meals/shopping.html", days=days, shopping=shopping_list(entries),
                           week=start.isoformat(), planned=len(entries))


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
    obj = Recipe.get_scoped_or_404(item_id, f"Recipe {item_id} not found")
    d = recipe_detail(obj)
    return render_template("meals/recipe_detail.html", d=d, week=week_start().isoformat())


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


@bp.get("/recipes/export")
@requires_role("viewer")
def export_csv():
    """Download the recipe library of the current workspace as CSV (any member role)."""
    return csv_export.csv_response()
