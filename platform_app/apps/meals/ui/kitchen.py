"""Kitchen pages: cooking mode, nutrition targets, experiments, events, leftovers and week tools."""
from datetime import date, datetime, timedelta

from flask import Blueprint, redirect, render_template, request, url_for
from sqlalchemy.orm import selectinload

from platform_app.apps.meals import MEALS, week_start
from platform_app.apps.meals.costs import latest_prices, recipe_cost, shopping_cost
from platform_app.apps.meals.experiments import add_run, create_experiment, promote_experiment
from platform_app.apps.meals.edits import parse_exclusions, save_targets
from platform_app.apps.meals.kitchen import (
    add_note, add_step, bakers_formula, cook_steps, save_version, scaled_ingredients,
)
from platform_app.apps.meals.models.experiment import Experiment
from platform_app.apps.meals.models.food import Food
from platform_app.apps.meals.models.food_price import FoodPrice
from platform_app.apps.meals.models.kitchen_event import EventDish, KitchenEvent
from platform_app.apps.meals.models.leftover import LOCATIONS, Leftover
from platform_app.apps.meals.models.nutrition_target import DAY_KINDS, DayKind, NutritionTarget
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
from platform_app.apps.meals.models.staple import StapleItem, StapleList
from platform_app.apps.meals.nutrition import day_nutrient_totals, week_nutrient_totals
from platform_app.apps.meals.plan_ops import copy_week, move_entry, plan_leftover
from platform_app.apps.meals.planner import MEAL_ORDER, Constraints, apply_partial_plan, explain_plan, plan_week
from platform_app.apps.meals.schedule import schedule_event
from platform_app.apps.meals.shopping import compute_shopping, week_entries
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.numbers import parse_finite
from platform_app.core.ui import (
    bool_field, flash_error, flash_ok, form_str, optional_float, optional_int, parse_date, require_write,
)
from platform_app.core.workspaces import current_workspace_id

bp = Blueprint("meals_kitchen", __name__, url_prefix="/meals")


def _recipe(item_id):
    return Recipe.get_scoped_or_404(item_id, f"Recipe {item_id} not found")


def _servings_arg(recipe):
    raw = request.args.get("servings") or request.form.get("servings")
    if not raw:
        return recipe.servings
    value = parse_finite(raw, field="servings", allow_negative=False)
    if value <= 0:
        raise ValueError("servings must be more than 0")
    return value


@bp.get("/recipes/<int:item_id>/cook")
@requires_role("viewer")
def cook_mode(item_id):
    recipe = _recipe(item_id)
    try:
        servings = _servings_arg(recipe)
        scaled = scaled_ingredients(recipe, servings)
        bakers = bakers_formula(recipe)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        servings = recipe.servings
        scaled = scaled_ingredients(recipe, servings)
        bakers = bakers_formula(recipe)
    step_i = optional_int_arg("step", 0)
    steps = cook_steps(recipe)
    if steps:
        step_i = max(0, min(step_i, len(steps) - 1))
    return render_template(
        "meals/cook.html", recipe=recipe, servings=servings,
        scaled=scaled, steps=steps, step_i=step_i,
        bakers=bakers, can_write=require_write())


def optional_int_arg(name, default=0):
    raw = request.args.get(name)
    if raw in (None, ""):
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@bp.post("/recipes/<int:item_id>/steps")
@requires_role("member")
def add_recipe_step(item_id):
    recipe = _recipe(item_id)
    try:
        add_step(recipe, form_str("instruction", required=True, max_len=4000),
                 kind=form_str("kind", max_len=20) or "prep",
                 duration_minutes=form_str("duration_minutes", max_len=10),
                 temperature_c=form_str("temperature_c", max_len=10),
                 equipment=form_str("equipment", max_len=200))
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals.recipe_detail_page", item_id=recipe.id))
    db.session.commit()
    flash_ok("Added a cooking step.")
    return redirect(url_for("meals.recipe_detail_page", item_id=recipe.id) + "#steps")


@bp.post("/recipes/<int:item_id>/notes")
@requires_role("member")
def add_recipe_note(item_id):
    recipe = _recipe(item_id)
    try:
        add_note(recipe, form_str("body", required=True, max_len=4000),
                 rating=form_str("rating", max_len=4), result=form_str("result", max_len=40),
                 cooked_on=parse_date("cooked_on"))
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals.recipe_detail_page", item_id=recipe.id))
    db.session.commit()
    flash_ok("Saved the cooking note.")
    return redirect(url_for("meals.recipe_detail_page", item_id=recipe.id) + "#notes")


@bp.post("/recipes/<int:item_id>/edit")
@requires_role("member")
def edit_recipe(item_id):
    recipe = _recipe(item_id)
    try:
        save_version(recipe, note=form_str("version_note", max_len=300) or "recipe edit")
        name = form_str("name", required=True)
        recipe.name = name
        recipe.servings = optional_int("servings")
        recipe.prep_minutes = optional_int("prep_minutes")
        recipe.cook_minutes = optional_int("cook_minutes")
        recipe.rest_minutes = optional_int("rest_minutes")
        recipe.ferment_minutes = optional_int("ferment_minutes")
        recipe.yield_amount = optional_float("yield_amount")
        recipe.yield_unit = form_str("yield_unit", max_len=20)
        recipe.serving_grams = optional_float("serving_grams")
        recipe.tags = form_str("tags")
        recipe.allergens = form_str("allergens", max_len=300)
        recipe.dietary = form_str("dietary", max_len=200)
        recipe.equipment = form_str("equipment", max_len=300)
        recipe.source_name = form_str("source_name", max_len=200)
        recipe.source_url = form_str("source_url", max_len=500)
        recipe.notes = form_str("notes", max_len=4000)
        recipe.instructions = form_str("instructions", max_len=5000)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals.recipe_detail_page", item_id=recipe.id))
    db.session.commit()
    flash_ok(f"Saved {recipe.name} as version {recipe.version}.")
    return redirect(url_for("meals.recipe_detail_page", item_id=recipe.id))


@bp.get("/nutrition")
@requires_role("viewer")
def nutrition_page():
    start = _week()
    days = [start + timedelta(days=i) for i in range(7)]
    ws = current_workspace_id()
    entries = week_entries(ws, start)
    people = 1
    totals = day_nutrient_totals(entries, days, people)
    kinds = {r.day: r.kind for r in db.session.execute(DayKind.scoped().where(
        DayKind.day >= days[0], DayKind.day <= days[-1])).scalars()}
    targets = {(t.day_kind, t.person_label): t for t in db.session.execute(NutritionTarget.scoped()).scalars()}
    rows = []
    for d in days:
        kind = kinds.get(d, "default")
        target = targets.get((kind, "household")) or targets.get(("default", "household"))
        rows.append({"day": d, "kind": kind, "target": target, "nutrients": totals[d]})
    return render_template(
        "meals/nutrition.html", start=start, rows=rows, week=week_nutrient_totals(totals),
        kinds=DAY_KINDS, targets=list(targets.values()), can_write=require_write(),
        prev_week=(start - timedelta(days=7)).isoformat(), next_week=(start + timedelta(days=7)).isoformat())


@bp.post("/nutrition/targets")
@requires_role("member")
def save_target():
    try:
        kind = form_str("day_kind", required=True, max_len=20)
        if kind not in DAY_KINDS:
            raise ValueError("unknown day kind")
        person = form_str("person_label", max_len=80) or "household"
        row = db.session.execute(NutritionTarget.scoped().where(
            NutritionTarget.day_kind == kind, NutritionTarget.person_label == person)).scalar()
        if row is None:
            row = NutritionTarget(workspace_id=current_workspace_id(), day_kind=kind, person_label=person)
            db.session.add(row)
        for field in ("kcal_min", "kcal_max", "protein_g", "carb_g", "fat_g", "fiber_g", "sodium_mg"):
            setattr(row, field, optional_float(field))
        row.notes = form_str("notes", max_len=300)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals_kitchen.nutrition_page"))
    db.session.commit()
    flash_ok(f"Saved {kind} targets for {person}. Planning ranges only, not medical advice.")
    return redirect(url_for("meals_kitchen.nutrition_page"))


@bp.post("/nutrition/day-kind")
@requires_role("member")
def save_day_kind():
    try:
        day = parse_date("day", required=True)
        kind = form_str("kind", required=True, max_len=20)
        if kind not in DAY_KINDS:
            raise ValueError("unknown day kind")
        row = db.session.execute(DayKind.scoped().where(DayKind.day == day)).scalar()
        if row is None:
            row = DayKind(workspace_id=current_workspace_id(), day=day)
            db.session.add(row)
        row.kind = kind
        row.notes = form_str("notes", max_len=200)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals_kitchen.nutrition_page"))
    db.session.commit()
    flash_ok(f"{day.isoformat()} marked as {kind}.")
    return redirect(url_for("meals_kitchen.nutrition_page", week=week_start(day).isoformat()))


@bp.get("/experiments")
@requires_role("viewer")
def experiments_page():
    rows = db.session.execute(Experiment.scoped().options(selectinload(Experiment.runs),
                                                          selectinload(Experiment.recipe))
                              .order_by(Experiment.id.desc())).scalars().all()
    recipes = db.session.execute(Recipe.scoped().order_by(Recipe.name).limit(200)).scalars().all()
    return render_template("meals/experiments.html", experiments=rows, recipes=recipes,
                           can_write=require_write())


@bp.post("/experiments")
@requires_role("member")
def create_experiment_page():
    try:
        create_experiment(current_workspace_id(), form_str("title", required=True),
                          recipe_id=optional_int("recipe_id"),
                          hypothesis=form_str("hypothesis", max_len=4000),
                          variables=form_str("variables", max_len=300))
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals_kitchen.experiments_page"))
    db.session.commit()
    flash_ok("Started the experiment.")
    return redirect(url_for("meals_kitchen.experiments_page"))


@bp.post("/experiments/<int:item_id>/runs")
@requires_role("member")
def add_experiment_run(item_id):
    exp = Experiment.get_scoped_or_404(item_id, f"Experiment {item_id} not found")
    try:
        add_run(exp, form_str("label", required=True), hydration=form_str("hydration", max_len=20),
                temperature_c=form_str("temperature_c", max_len=20),
                ferment_hours=form_str("ferment_hours", max_len=20),
                flour_blend=form_str("flour_blend", max_len=200),
                ratio_note=form_str("ratio_note", max_len=200),
                observation=form_str("observation", max_len=4000),
                rating=form_str("rating", max_len=4))
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals_kitchen.experiments_page"))
    db.session.commit()
    flash_ok("Recorded the run.")
    return redirect(url_for("meals_kitchen.experiments_page"))


@bp.post("/experiments/<int:item_id>/promote")
@requires_role("member")
def promote_experiment_page(item_id):
    exp = Experiment.get_scoped_or_404(item_id, f"Experiment {item_id} not found")
    recipe = promote_experiment(exp)
    db.session.commit()
    flash_ok(f"Promoted to recipe {recipe.name}.")
    return redirect(url_for("meals.recipe_detail_page", item_id=recipe.id))


@bp.get("/events")
@requires_role("viewer")
def events_page():
    events = db.session.execute(KitchenEvent.scoped().options(
        selectinload(KitchenEvent.dishes).selectinload(EventDish.recipe)).order_by(
        KitchenEvent.serve_at.desc())).scalars().all()
    recipes = db.session.execute(Recipe.scoped().order_by(Recipe.name).limit(200)).scalars().all()
    selected = None
    schedule = None
    raw = request.args.get("event")
    if raw:
        selected = KitchenEvent.get_scoped_or_404(int(raw), "Event not found")
        schedule = schedule_event(selected)
    elif events:
        selected = events[0]
        schedule = schedule_event(selected)
    return render_template("meals/events.html", events=events, recipes=recipes, selected=selected,
                           schedule=schedule, can_write=require_write())


@bp.post("/events")
@requires_role("member")
def create_event():
    try:
        name = form_str("name", required=True)
        serve_raw = form_str("serve_at", required=True, max_len=20)
        serve_at = datetime.fromisoformat(serve_raw)
        people = optional_int("people") or 4
        event = KitchenEvent(workspace_id=current_workspace_id(), name=name, serve_at=serve_at,
                             people=people, notes=form_str("notes", max_len=2000))
        db.session.add(event)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals_kitchen.events_page"))
    db.session.commit()
    flash_ok(f"Created event {event.name}.")
    return redirect(url_for("meals_kitchen.events_page", event=event.id))


@bp.post("/events/<int:item_id>/dishes")
@requires_role("member")
def add_event_dish(item_id):
    event = KitchenEvent.get_scoped_or_404(item_id, f"Event {item_id} not found")
    try:
        recipe_id = optional_int("recipe_id")
        recipe = _recipe(recipe_id) if recipe_id else None
        if recipe is None:
            raise ValueError("recipe is required")
        db.session.add(EventDish(workspace_id=event.workspace_id, event_id=event.id, recipe_id=recipe.id,
                                 servings=optional_int("servings") or recipe.servings,
                                 serve_offset_minutes=optional_int("serve_offset_minutes") or 0))
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals_kitchen.events_page", event=event.id))
    db.session.commit()
    flash_ok("Added a dish.")
    return redirect(url_for("meals_kitchen.events_page", event=event.id))


@bp.get("/leftovers")
@requires_role("viewer")
def leftovers_page():
    rows = db.session.execute(Leftover.scoped().options(selectinload(Leftover.recipe))
                              .order_by(Leftover.id.desc())).scalars().all()
    recipes = db.session.execute(Recipe.scoped().order_by(Recipe.name).limit(200)).scalars().all()
    return render_template("meals/leftovers.html", leftovers=rows, recipes=recipes, meals=MEALS,
                           locations=LOCATIONS, can_write=require_write(), today=date.today().isoformat())


@bp.post("/leftovers")
@requires_role("member")
def add_leftover():
    try:
        recipe = _recipe(optional_int("recipe_id"))
        servings = optional_float("servings")
        if servings is None or servings <= 0:
            raise ValueError("servings must be more than 0")
        location = form_str("location", max_len=20) or "fridge"
        if location not in LOCATIONS:
            raise ValueError("unknown location")
        db.session.add(Leftover(workspace_id=current_workspace_id(), recipe_id=recipe.id, servings=servings,
                                location=location, stored_on=parse_date("stored_on"),
                                expires_on=parse_date("expires_on"), note=form_str("note")))
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals_kitchen.leftovers_page"))
    db.session.commit()
    flash_ok("Saved the leftover.")
    return redirect(url_for("meals_kitchen.leftovers_page"))


@bp.post("/leftovers/<int:item_id>/plan")
@requires_role("member")
def plan_leftover_page(item_id):
    leftover = Leftover.get_scoped_or_404(item_id, f"Leftover {item_id} not found")
    try:
        day = parse_date("day", required=True)
        meal = form_str("meal", required=True)
        if meal not in MEALS:
            raise ValueError("invalid meal")
        plan_leftover(current_workspace_id(), leftover, day, meal, optional_float("servings"))
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals_kitchen.leftovers_page"))
    db.session.commit()
    flash_ok("Planned the leftover.")
    return redirect(url_for("meals.home", week=week_start(day).isoformat()))


@bp.post("/plan/copy-week")
@requires_role("member")
def copy_week_page():
    try:
        target = week_start(date.fromisoformat(request.form.get("week") or ""))
    except ValueError:
        target = week_start()
    added = copy_week(current_workspace_id(), target - timedelta(days=7), target)
    db.session.commit()
    flash_ok(f"Copied {added} meal(s) from the previous week.")
    return redirect(url_for("meals.home", week=target.isoformat()))


@bp.post("/plan-entries/<int:item_id>/move")
@requires_role("member")
def move_plan_entry(item_id):
    entry = PlanEntry.get_scoped_or_404(item_id, f"Plan entry {item_id} not found")
    try:
        day = parse_date("day", required=True)
        meal = form_str("meal", required=True)
        if meal not in MEALS:
            raise ValueError("invalid meal")
        move_entry(entry, day, meal)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals.home"))
    db.session.commit()
    flash_ok("Moved the meal.")
    return redirect(url_for("meals.home", week=week_start(day).isoformat()))


@bp.post("/plan/partial")
@requires_role("member")
def partial_plan():
    try:
        start = week_start(date.fromisoformat(request.form.get("week") or ""))
    except ValueError:
        start = week_start()
    try:
        lo, hi = optional_float("kcal_min"), optional_float("kcal_max")
        if lo is None or hi is None:
            raise ValueError("enter a calorie range")
        meals = tuple(m for m in MEAL_ORDER if bool_field(f"meal_{m}"))
        c = Constraints(kcal_min=lo, kcal_max=hi, exclusions=parse_exclusions(form_str("exclusions", max_len=1000)),
                        meals=meals or ("breakfast", "lunch", "dinner"),
                        people=optional_int("people") or 1, max_portions=optional_int("max_portions") or 2)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals_plan.week_page", week=start.isoformat()))
    result = plan_week(current_workspace_id(), start, c)
    save_targets(current_workspace_id(), start, c)
    written = apply_partial_plan(current_workspace_id(), result)
    db.session.commit()
    notes = " ".join(explain_plan(result)[:6])
    flash_ok(f"Wrote {written} meal(s). {notes}")
    return redirect(url_for("meals_plan.week_page", week=start.isoformat()))


@bp.get("/prices")
@requires_role("viewer")
def prices_page():
    prices = db.session.execute(FoodPrice.scoped().options(selectinload(FoodPrice.food))
                                .order_by(FoodPrice.id.desc()).limit(200)).scalars().all()
    foods = db.session.execute(Food.scoped().order_by(Food.description).limit(500)).scalars().all()
    recipes = db.session.execute(Recipe.scoped().options(
        selectinload(Recipe.ingredient_rows).selectinload(RecipeIngredient.food)).order_by(Recipe.name)).scalars().all()
    price_map = latest_prices(current_workspace_id())
    costs = [(r, recipe_cost(r, price_map)) for r in recipes]
    staples = db.session.execute(StapleList.scoped().options(selectinload(StapleList.items)
                                                            .selectinload(StapleItem.food))).scalars().all()
    shop = compute_shopping(current_workspace_id(), week_start())
    return render_template("meals/prices.html", prices=prices, foods=foods, costs=costs, staples=staples,
                           shop_cost=shopping_cost(shop["items"], price_map), can_write=require_write())


@bp.post("/prices")
@requires_role("member")
def add_price():
    try:
        food_id = optional_int("food_id")
        food = db.session.execute(Food.scoped().where(Food.id == food_id)).scalar() if food_id else None
        if food is None:
            raise ValueError("food not found in this workspace")
        package = optional_float("package_grams")
        price = optional_float("price")
        if package is None or package <= 0 or price is None or price < 0:
            raise ValueError("package grams and price are required")
        db.session.add(FoodPrice(workspace_id=current_workspace_id(), food=food, package_grams=package,
                                 price=price, store_name=form_str("store_name", max_len=80),
                                 purchased_on=parse_date("purchased_on"), note=form_str("note")))
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("meals_kitchen.prices_page"))
    db.session.commit()
    flash_ok("Saved the purchase price.")
    return redirect(url_for("meals_kitchen.prices_page"))


@bp.post("/staples")
@requires_role("member")
def add_staple_list():
    name = form_str("name", required=True)
    db.session.add(StapleList(workspace_id=current_workspace_id(), name=name, notes=form_str("notes")))
    db.session.commit()
    flash_ok("Saved the staple list.")
    return redirect(url_for("meals_kitchen.prices_page"))


def _week():
    try:
        return week_start(date.fromisoformat(request.args["week"])) if request.args.get("week") else week_start()
    except ValueError:
        return week_start()
