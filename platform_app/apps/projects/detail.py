"""Project detail (P4.6): one project of the current workspace with progress/budget metrics
and tasks grouped by kanban status. Used by /projects/<id> and /api/v1/projects/<id>/detail.
"""
from datetime import date

from platform_app.apps.projects import TASK_STATUSES
from platform_app.apps.projects.models.task import Task
from platform_app.apps.projects.progress import project_progress
from platform_app.core.extensions import db


def project_detail(project, *, today: date | None = None) -> dict:
    """Build the detail payload for one project already resolved in its workspace."""
    today = today or date.today()
    tasks = db.session.execute(
        db.select(Task).where(
            Task.workspace_id == project.workspace_id,
            Task.project_id == project.id,
        ).order_by(Task.due_date.is_(None), Task.due_date, Task.id)
    ).scalars().all()
    progress = project_progress(project, tasks, today=today)
    board = {s: [t for t in tasks if t.status == s] for s in TASK_STATUSES}
    return {
        "project": project,
        "progress": progress,
        "tasks": tasks,
        "board": board,
        "task_statuses": TASK_STATUSES,
    }
