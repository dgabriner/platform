"""Budget math: planned, committed, and actual stay separate."""
from datetime import date


def _sum(items, spend_kind=None, category=None):
    total = 0.0
    for item in items:
        if spend_kind is not None and item.spend_kind != spend_kind:
            continue
        if category is not None and item.category != category:
            continue
        total += item.amount or 0
    return round(total, 2)


def budget_snapshot(project, items, *, today: date | None = None) -> dict:
    today = today or date.today()
    planned = _sum(items, "planned")
    committed = _sum(items, "committed")
    actual = _sum(items, "actual")
    budget = project.budget
    contingency = project.contingency or 0.0
    remaining_budget = None if budget is None else round(budget - actual, 2)
    remaining_contingency = round(contingency - max(0.0, actual - (budget or 0.0) + contingency), 2) \
        if budget is not None else contingency
    # Remaining contingency is the unused contingency after actuals pass the planned budget.
    if budget is None:
        remaining_contingency = contingency
    else:
        overrun = max(0.0, actual - budget)
        remaining_contingency = round(contingency - overrun, 2)
    estimate_at_complete = round(max(planned, committed + max(0.0, planned - committed), actual), 2)
    if planned:
        estimate_at_complete = round(max(planned, actual + max(0.0, committed - actual)), 2)
    variance = None if budget is None else round(budget - actual, 2)
    upcoming = [
        item for item in items
        if item.spend_kind in ("planned", "committed")
        and item.category in ("purchase", "material", "vendor")
        and (item.needed_by is None or item.needed_by >= today)
        and item.paid_on is None
    ]
    upcoming.sort(key=lambda i: (i.needed_by is None, i.needed_by or today, i.id))
    concern = False
    if budget is not None and actual > budget:
        concern = True
    if remaining_contingency < 0:
        concern = True
    if budget is not None and planned > budget + contingency:
        concern = True
    return {
        "planned": planned,
        "committed": committed,
        "actual": actual,
        "budget": budget,
        "budget_spent": project.budget_spent,
        "contingency": contingency,
        "remaining_budget": remaining_budget,
        "remaining_contingency": remaining_contingency,
        "variance": variance,
        "estimate_at_complete": estimate_at_complete,
        "upcoming": upcoming,
        "concern": concern,
        "assumptions": (
            "Planned rows are estimates, not payments. Committed rows are orders or contracts. "
            "Actual rows are payments. Contingency is separate from the planned budget."
        ),
    }
