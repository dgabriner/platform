"""Task due soon checker. A blank task means every open task in the workspace."""
from datetime import timedelta

from platform_app.apps.projects.models.task import Task
from platform_app.core.extensions import db
from platform_app.core.utils import display_today, path_for

_DONE = "done"


def check_task_due(rule, today=None) -> dict:
    """One hit per open task whose due date is today + window_days or earlier.

    event_key is the task and its due date, so the same due date notifies once. A later
    due date is a new key. Done tasks and tasks with no due date are skipped."""
    if rule.window_days is None:
        return {"state": "no_data", "hits": []}
    today = today or display_today()
    horizon = today + timedelta(days=int(rule.window_days))
    stmt = db.select(Task).where(
        Task.workspace_id == rule.workspace_id,
        Task.status != _DONE,
        Task.due_date.is_not(None),
        Task.due_date <= horizon,
    ).order_by(Task.due_date, Task.id)
    if rule.subject_id:
        stmt = stmt.where(Task.id == rule.subject_id)
    tasks = db.session.execute(stmt).scalars().all()
    if rule.subject_id and not tasks:
        owned = db.session.get(Task, rule.subject_id)
        if owned is None or owned.workspace_id != rule.workspace_id:
            return {"state": "no_data", "hits": []}
        return {"state": "clear", "hits": []}
    if not tasks:
        return {"state": "clear", "hits": []}
    hits = []
    for task in tasks:
        hits.append({
            "event_key": f"task:{task.id}:{task.due_date.isoformat()}",
            "title": f"Alert: {task.title} is due {task.due_date.isoformat()}"[:200],
            "body": (f"{task.title} is due {task.due_date.isoformat()} "
                     f"(within {int(rule.window_days)} days)."),
            "url": path_for("projects.detail", item_id=task.project_id) + f"#task-{task.id}",
        })
    return {"state": "hits", "hits": hits}


def task_choices():
    rows = db.session.execute(Task.scoped().order_by(Task.title).limit(200)).scalars()
    return [("", "Any open task")] + [(str(t.id), t.title[:80]) for t in rows]


def task_label(rule) -> str:
    if not rule.subject_id:
        return "any open task"
    task = db.session.get(Task, rule.subject_id)
    if task is None or task.workspace_id != rule.workspace_id:
        return f"task {rule.subject_id}"
    return task.title[:80]


def task_in_workspace(subject_id, workspace_id: int) -> bool:
    if subject_id in (None, ""):
        return True
    task = db.session.get(Task, int(subject_id))
    return task is not None and task.workspace_id == workspace_id


CHECKS = {"task_due": check_task_due}
CHOICES = {"task_due": task_choices}
LABELS = {"task_due": task_label}
VERIFIERS = {"task_due": task_in_workspace}
