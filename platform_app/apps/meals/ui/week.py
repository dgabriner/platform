"""Week plan page (C8): calories per person per day against the week's targets, and the plan
helper. The helper is deterministic (see planner.py): it fills the empty meal slots with
recipes that have nutrition, keeps each day inside the calorie range and skips recipes that
match an exclusion word. Preview shows the plan; "Fill empty slots" writes it only when every
day fits."""
from datetime import date, timedelta

from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.apps.meals import week_start
from platform_app.apps.meals.edits import EditError, parse_exclusions, save_targets, targets_for
from platform_app.apps.meals.nutrition import day_totals, entry_kcal
from platform_app.apps.meals.planner import MEAL_ORDER, Constraints, apply_plan, plan_week
from platform_app.apps.meals.shopping import week_entries
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import bool_field, flash_error, flash_ok, form_str, optional_float, optional_int, require_write
from platform_app.core.workspaces import current_workspace_id

bp = Blueprint("meals_plan", __name__, url_prefix="/meals/plan")

DEFAULT_TARGETS = {"kcal_min": 1800, "kcal_max": 2200, "people": 1, "exclusions": "",
                   "meals": ("breakfast", "lunch", "dinner"), "max_portions": 2}


def _week(raw) -> date:
    try:
        return week_start(date.fromisoformat(raw)) if raw else week_start()
    except ValueError:
        return week_start()


def _form_values(targets):
    if targets is None:
        return dict(DEFAULT_TARGETS)
    return {"kcal_min": targets.kcal_min, "kcal_max": targets.kcal_max, "people": targets.people,
            "exclusions": targets.exclusions or "", "max_portions": 2,
            "meals": tuple(m.strip() for m in (targets.meals or "").split(",") if m.strip())}


def _constraints():
    lo, hi = optional_float("kcal_min"), optional_float("kcal_max")
    if lo is None or hi is None:
        raise ValueError("enter a calorie range (min and max per person per day)")
    meals = tuple(m for m in MEAL_ORDER if bool_field(f"meal_{m}"))
    return Constraints(kcal_min=lo, kcal_max=hi, exclusions=parse_exclusions(form_str("exclusions", max_len=1000)),
                       meals=meals, people=optional_int("people") or 1,
                       max_portions=optional_int("max_portions") or 2)


def _render(start, values, result=None):
    ws = current_workspace_id()
    days = [start + timedelta(days=i) for i in range(7)]
    targets = targets_for(ws, start)
    people = targets.people if targets else int(values.get("people") or 1)
    entries = week_entries(ws, start)
    totals = day_totals(entries, days, people)
    rows = []
    for d in days:
        day_entries = [e for e in entries if e.day == d]
        rows.append({"day": d, "kcal": totals[d]["kcal"], "unknown": totals[d]["unknown"],
                     "entries": [(e, entry_kcal(e, people)) for e in day_entries],
                     "in_range": None if targets is None else targets.kcal_min <= totals[d]["kcal"] <= targets.kcal_max})
    return render_template("meals/plan.html", start=start, rows=rows, targets=targets, values=values,
                           meals=MEAL_ORDER, result=result, planned=len(entries), people=people,
                           prev_week=(start - timedelta(days=7)).isoformat(),
                           next_week=(start + timedelta(days=7)).isoformat(), can_write=require_write())


@bp.get("/")
@requires_role("viewer")
def week_page():
    start = _week(request.args.get("week"))
    return _render(start, _form_values(targets_for(current_workspace_id(), start)))


@bp.post("/suggest")
@requires_role("member")
def suggest():
    """Preview (default) or apply the plan helper for the week's empty slots."""
    start = _week(request.form.get("week"))
    values = {"kcal_min": request.form.get("kcal_min", ""), "kcal_max": request.form.get("kcal_max", ""),
              "people": request.form.get("people", "1"), "exclusions": request.form.get("exclusions", ""),
              "max_portions": request.form.get("max_portions", "2"),
              "meals": tuple(m for m in MEAL_ORDER if bool_field(f"meal_{m}"))}
    try:
        c = _constraints()
    except (ValueError, TypeError, EditError) as exc:
        flash_error(str(exc))
        return _render(start, values), 422
    ws = current_workspace_id()
    result = plan_week(ws, start, c)
    if request.form.get("action") != "apply":
        return _render(start, values, result)
    save_targets(ws, start, c)
    applied = apply_plan(ws, result)
    db.session.commit()
    if applied:
        flash_ok(f"Planned {applied} meal(s); every day is between {c.kcal_min:.0f} and {c.kcal_max:.0f} kcal per person.")
    elif result.ok:
        flash_ok("Targets saved. No empty slots to fill.")
    else:
        flash_error("Targets saved, but no plan was written: "
                    + ", ".join(f"{u['day']} (closest {u['closest_kcal']:.0f} kcal)" for u in result.unmet[:7]))
    return redirect(url_for("meals_plan.week_page", week=start.isoformat()))
