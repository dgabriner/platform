"""Week operations: copy a previous week, move a slot, attach leftovers."""
from datetime import timedelta

from platform_app.apps.meals.models.leftover import Leftover
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.core.extensions import db
from platform_app.core.numbers import parse_finite


def copy_week(workspace_id: int, source_start, target_start) -> int:
    """Copy plan entries from one Monday week onto another. Existing target slots stay."""
    if source_start == target_start:
        return 0
    source = db.session.execute(db.select(PlanEntry).where(
        PlanEntry.workspace_id == workspace_id,
        PlanEntry.day >= source_start,
        PlanEntry.day <= source_start + timedelta(days=6))).scalars().all()
    existing = {(e.day, e.meal, e.recipe_id) for e in db.session.execute(db.select(PlanEntry).where(
        PlanEntry.workspace_id == workspace_id,
        PlanEntry.day >= target_start,
        PlanEntry.day <= target_start + timedelta(days=6))).scalars()}
    delta = target_start - source_start
    added = 0
    for entry in source:
        day = entry.day + delta
        key = (day, entry.meal, entry.recipe_id)
        if key in existing:
            continue
        db.session.add(PlanEntry(
            workspace_id=workspace_id, recipe_id=entry.recipe_id, day=day, meal=entry.meal,
            servings=entry.servings, notes=entry.notes, serve_time=entry.serve_time,
            fueling=entry.fueling, is_leftover=entry.is_leftover, leftover_id=entry.leftover_id))
        existing.add(key)
        added += 1
    return added


def move_entry(entry, day, meal) -> PlanEntry:
    entry.day = day
    entry.meal = meal
    return entry


def plan_leftover(workspace_id: int, leftover: Leftover, day, meal, servings=None) -> PlanEntry:
    amount = leftover.servings if servings is None else parse_finite(servings, field="servings", allow_negative=False)
    if amount <= 0:
        raise ValueError("servings must be more than 0")
    if amount > leftover.servings + 1e-9:
        raise ValueError("not enough leftover servings")
    whole = int(amount) if amount == int(amount) else None
    entry = PlanEntry(workspace_id=workspace_id, recipe_id=leftover.recipe_id, day=day, meal=meal,
                      servings=whole, notes=f"leftover #{leftover.id}", is_leftover=True, leftover_id=leftover.id)
    leftover.servings = leftover.servings - amount
    db.session.add(entry)
    return entry
