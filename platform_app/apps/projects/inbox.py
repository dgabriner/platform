"""Open-task buckets and area grouping for the projects home page.

Overdue wins over due soon. Due soon wins over stale. A done task is in none of them.
Stale means an open task that is not overdue and not due within DUE_SOON_DAYS, and whose
last touch (updated_at, or created_at when it was never edited) is at least STALE_DAYS ago.
"""
from datetime import date, timedelta

from platform_app.apps.projects import DUE_SOON_DAYS, STALE_DAYS, SUGGESTED_AREAS

BUCKETS = ("overdue", "due_soon", "stale")


def task_bucket(task, *, today: date | None = None) -> str | None:
    """Return overdue, due_soon, stale, or None."""
    today = today or date.today()
    if task.status == "done":
        return None
    if task.due_date is not None and task.due_date < today:
        return "overdue"
    soon_through = today + timedelta(days=DUE_SOON_DAYS)
    if task.due_date is not None and task.due_date <= soon_through:
        return "due_soon"
    touched = task.updated_at or task.created_at
    if touched is not None and touched.date() <= today - timedelta(days=STALE_DAYS):
        return "stale"
    return None


def buckets(tasks, *, today: date | None = None) -> dict:
    """Group tasks into the three inbox lists. Order inside each list is left as given."""
    out = {name: [] for name in BUCKETS}
    for task in tasks:
        name = task_bucket(task, today=today)
        if name:
            out[name].append(task)
    return out


def group_by_area(projects) -> list[tuple[str, list]]:
    """Projects grouped for the home page.

    Suggested areas come first (only when they have a project), then any other area
    A to Z, then projects with no area.
    """
    found: dict = {}
    for project in projects:
        key = (project.area or "").strip() or None
        found.setdefault(key, []).append(project)
    ordered = []
    for name in SUGGESTED_AREAS:
        if name in found:
            ordered.append((name, found.pop(name)))
    for name in sorted(key for key in found if key is not None):
        ordered.append((name, found.pop(name)))
    if None in found:
        ordered.append(("No area", found.pop(None)))
    return ordered
