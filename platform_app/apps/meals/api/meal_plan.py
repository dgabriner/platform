"""/api/v1/meal-plan (C8): the week with calories per person per day against the week targets,
and the plan helper (deterministic; fills empty slots within a calorie range and without
excluded foods). Uses the plan entry token scopes (plan_entries:read, plan_entries:write)."""
from datetime import date, timedelta

from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate

from platform_app.apps.meals import week_start
from platform_app.apps.meals.edits import EditError, parse_exclusions, save_targets, targets_for
from platform_app.apps.meals.nutrition import day_totals, entry_kcal
from platform_app.apps.meals.planner import MEAL_ORDER, Constraints, apply_plan, plan_week
from platform_app.apps.meals.shopping import week_entries
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint("meal_plan_api", __name__, url_prefix="/api/v1/meal-plan",
                description="Meal Planner week view and plan helper (read: viewer, write: member; "
                            "token scopes: plan_entries:read, plan_entries:write)")


class MealWeekQuerySchema(Schema):
    week = fields.Date(metadata={"description": "any day of the week (default: this week)"})


class MealSuggestSchema(Schema):
    week = fields.Date(metadata={"description": "any day of the week (default: this week)"})
    kcal_min = fields.Float(required=True, validate=validate.Range(min=1, max=20000))
    kcal_max = fields.Float(required=True, validate=validate.Range(min=1, max=20000))
    exclusions = fields.List(fields.String(validate=validate.Length(max=40)), load_default=list)
    meals = fields.List(fields.String(validate=validate.OneOf(MEAL_ORDER)),
                        load_default=lambda: ["breakfast", "lunch", "dinner"])
    people = fields.Integer(load_default=1, validate=validate.Range(min=1, max=20))
    max_portions = fields.Integer(load_default=2, validate=validate.Range(min=1, max=4))
    apply = fields.Boolean(load_default=False, metadata={"description": "write the plan when every day fits"})


def _week(value: date | None) -> date:
    return week_start(value) if value else week_start()


def week_payload(ws: int, start: date) -> dict:
    days = [start + timedelta(days=i) for i in range(7)]
    targets = targets_for(ws, start)
    people = targets.people if targets else 1
    entries = week_entries(ws, start)
    totals = day_totals(entries, days, people)
    lo, hi = (targets.kcal_min, targets.kcal_max) if targets else (None, None)
    return {
        "week_start": start.isoformat(),
        "targets": None if targets is None else {"kcal_min": lo, "kcal_max": hi, "people": people,
                                                 "exclusions": targets.exclusion_list(), "meals": targets.meals},
        "days": [{"day": d.isoformat(), "kcal": round(totals[d]["kcal"], 1), "unknown": totals[d]["unknown"],
                  "in_range": None if lo is None else bool(lo <= totals[d]["kcal"] <= hi),
                  "entries": [{"id": e.id, "meal": e.meal, "recipe_id": e.recipe_id, "recipe": e.recipe.name,
                               "servings": e.servings,
                               "kcal": None if entry_kcal(e, people) is None else round(entry_kcal(e, people), 1)}
                              for e in entries if e.day == d]} for d in days],
    }


def suggest_payload(result, applied: int) -> dict:
    return {"ok": result.ok, "applied": applied, "source": result.source,
            "slots": [{**s, "kcal": round(s["kcal"], 1)} for s in result.slots],
            "day_kcal": {d: round(k, 1) for d, k in result.day_kcal.items()},
            "unmet": result.unmet, "skipped": result.skipped, "notes": result.notes}


@blp.get("/week")
@blp.doc(security=BEARER)
@blp.arguments(MealWeekQuerySchema, location="query")
@requires_role("viewer")
@requires_scope("plan_entries:read")
def get_week(args):
    """Plan entries of the week with kcal per person per day and whether each day is in range."""
    return week_payload(current_workspace_id(), _week(args.get("week")))


@blp.post("/suggest")
@blp.doc(security=BEARER)
@blp.arguments(MealSuggestSchema)
@requires_role("member")
@requires_scope("plan_entries:write")
def suggest(data):
    """Run the plan helper for the week's empty slots. With `apply`, the plan is written only
    when every day fits the range (`ok`); the targets are saved for the week either way."""
    try:
        c = Constraints(kcal_min=data["kcal_min"], kcal_max=data["kcal_max"],
                        exclusions=parse_exclusions(data["exclusions"]), meals=tuple(data["meals"]),
                        people=data["people"], max_portions=data["max_portions"])
    except (ValueError, EditError) as exc:
        abort(422, message=str(exc))
    ws, start = current_workspace_id(), _week(data.get("week"))
    result = plan_week(ws, start, c)
    applied = 0
    if data["apply"]:
        save_targets(ws, start, c)
        applied = apply_plan(ws, result)
        db.session.commit()
    return suggest_payload(result, applied)
