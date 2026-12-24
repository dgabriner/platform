"""Event meal schedule: walk each dish backward from its serve time."""
from datetime import timedelta

from platform_app.apps.meals.kitchen import cook_steps
from platform_app.apps.meals.nutrition import recipe_servings


def dish_serve_at(event, dish):
    offset = int(dish.serve_offset_minutes or 0)
    return event.serve_at + timedelta(minutes=offset)


def schedule_dish(event, dish) -> list[dict]:
    """Steps in cooking order, each with start and end, ending at the dish serve time."""
    recipe = dish.recipe
    steps = cook_steps(recipe) if recipe is not None else []
    end = dish_serve_at(event, dish)
    timed = []
    cursor = end
    for step in reversed(steps):
        minutes = step.get("duration_minutes")
        if minutes is None:
            minutes = 0
        start = cursor - timedelta(minutes=int(minutes))
        timed.append({
            "recipe": recipe.name if recipe is not None else "",
            "recipe_id": recipe.id if recipe is not None else None,
            "kind": step["kind"],
            "instruction": step["instruction"],
            "duration_minutes": minutes,
            "start": start,
            "end": cursor,
            "servings": dish.servings or (recipe_servings(recipe) if recipe is not None else 1),
        })
        cursor = start
    timed.reverse()
    return timed


def schedule_event(event) -> dict:
    """All dish timelines plus a combined clock, earliest start first."""
    dishes = []
    clock = []
    for dish in event.dishes:
        rows = schedule_dish(event, dish)
        dishes.append({"dish": dish, "steps": rows,
                       "starts_at": rows[0]["start"] if rows else dish_serve_at(event, dish)})
        clock.extend(rows)
    clock.sort(key=lambda r: (r["start"], r["recipe"], r["instruction"]))
    starts = [d["starts_at"] for d in dishes if d["starts_at"] is not None]
    return {
        "event": event,
        "dishes": dishes,
        "clock": clock,
        "starts_at": min(starts) if starts else event.serve_at,
        "serve_at": event.serve_at,
    }
