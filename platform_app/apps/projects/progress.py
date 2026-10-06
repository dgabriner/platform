"""Progress and budget tracking: percent done, hours/budget used, overdue tasks by urgency."""
from datetime import date


def project_progress(project, tasks, *, today: date | None = None) -> dict:
    """Metrics for one project from its tasks."""
    today = today or date.today()
    total = len(tasks)
    done = sum(1 for t in tasks if t.status == "done")
    pct = round(done / total * 100.0, 1) if total else 0.0
    hours_planned = sum(t.estimate_hours or 0 for t in tasks)
    hours_used = sum(t.hours_spent or 0 for t in tasks)
    overdue = [t for t in tasks if t.due_date and t.due_date < today and t.status != "done"]
    return {
        "project": project,
        "tasks": tasks,
        "total_tasks": total,
        "done_tasks": done,
        "percent_done": pct,
        "hours_planned": round(hours_planned, 2),
        "hours_used": round(hours_used, 2),
        "budget": project.budget,
        "budget_spent": project.budget_spent,
        "overdue": overdue,
        "overdue_count": len(overdue),
    }


def urgency_key(row: dict, *, today: date | None = None):
    """Sort key: more overdue first, then closer target_date, then lower percent done."""
    today = today or date.today()
    project = row["project"]
    # Negative overdue count so more overdue sorts first when reversing... use tuple ascending
    # with negated counts.
    target = project.target_date
    days_to_target = (target - today).days if target else 10_000
    return (-row["overdue_count"], days_to_target, row["percent_done"])


def projects_by_urgency(projects, tasks_by_project, *, today: date | None = None) -> list[dict]:
    today = today or date.today()
    rows = [
        project_progress(p, tasks_by_project.get(p.id, []), today=today)
        for p in projects
    ]
    rows.sort(key=lambda r: urgency_key(r, today=today))
    return rows
