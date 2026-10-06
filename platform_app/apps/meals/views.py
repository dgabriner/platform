"""Meal Planner pages. Every page reads only the current workspace's rows."""
from datetime import date, timedelta

from flask import Blueprint, render_template, request

from platform_app.apps.meals import MEALS, week_start
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db

bp = Blueprint("meals", __name__, url_prefix="/meals")


@bp.get("/")
@requires_role("viewer")
def home():
    try:
        start = week_start(date.fromisoformat(request.args["week"])) if request.args.get("week") else week_start()
    except ValueError:
        start = week_start()
    days = [start + timedelta(days=i) for i in range(7)]
    entries = db.session.execute(PlanEntry.scoped().where(PlanEntry.day >= days[0], PlanEntry.day <= days[-1])
                                 .order_by(PlanEntry.day, PlanEntry.id)).scalars().all()
    grid = {(d, m): [] for d in days for m in MEALS}
    for e in entries:
        grid.setdefault((e.day, e.meal), []).append(e)
    recipes = db.session.execute(Recipe.scoped().order_by(Recipe.name).limit(200)).scalars().all()
    return render_template("meals/home.html", days=days, meals=MEALS, grid=grid, recipes=recipes,
                           planned=len(entries), prev_week=(start - timedelta(days=7)).isoformat(),
                           next_week=(start + timedelta(days=7)).isoformat())
