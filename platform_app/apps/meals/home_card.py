"""This week's plan card for the home dashboard."""
from datetime import timedelta

from flask import url_for

from platform_app.apps.meals import week_start
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.core.example import looks_like_example
from platform_app.core.extensions import db
from platform_app.core.home_cards import card


def build_home_card(user):
    href = url_for("meals.home")
    start = week_start()
    end = start + timedelta(days=6)
    rows = db.session.execute(
        PlanEntry.scoped().where(PlanEntry.day >= start, PlanEntry.day <= end)).scalars().all()
    if not rows:
        return card("meals", "Meals", href, "Nothing planned",
                    "Add recipes to this week to build a shopping list.", empty=True)
    example = any(
        looks_like_example(e.recipe.name if e.recipe is not None else "", e.notes) for e in rows)
    noun = "meal" if len(rows) == 1 else "meals"
    detail = f"Week of {start.strftime('%b %d')}."
    if example:
        detail += " Example meals from the demo seed."
    return card("meals", "Meals", href, f"{len(rows)} {noun} planned", detail, example=example)
