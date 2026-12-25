"""Project detail (P4.6): one project of the current workspace with progress/budget metrics
and tasks grouped by kanban status. Used by /projects/<id> and /api/v1/projects/<id>/detail.
"""
from datetime import date

from platform_app.apps.projects import TASK_STATUSES
from platform_app.apps.projects.costs import budget_snapshot
from platform_app.apps.projects.hierarchy import is_blocked, unfinished_blockers
from platform_app.apps.projects.models.assignment import Assignment
from platform_app.apps.projects.models.checklist_item import ChecklistItem
from platform_app.apps.projects.models.cost_item import CostItem
from platform_app.apps.projects.models.milestone import Milestone
from platform_app.apps.projects.models.note import Note
from platform_app.apps.projects.models.task import Task
from platform_app.apps.projects.models.task_dep import TaskDep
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
    milestones = db.session.execute(
        db.select(Milestone).where(
            Milestone.workspace_id == project.workspace_id,
            Milestone.project_id == project.id,
        ).order_by(Milestone.sort_order.is_(None), Milestone.sort_order, Milestone.id)
    ).scalars().all()
    costs = db.session.execute(
        db.select(CostItem).where(
            CostItem.workspace_id == project.workspace_id,
            CostItem.project_id == project.id,
        ).order_by(CostItem.id)
    ).scalars().all()
    notes = db.session.execute(
        db.select(Note).where(
            Note.workspace_id == project.workspace_id,
            Note.project_id == project.id,
        ).order_by(Note.id.desc())
    ).scalars().all()
    task_ids = [t.id for t in tasks]
    deps = []
    checks = []
    assignments = []
    if task_ids:
        deps = db.session.execute(
            db.select(TaskDep).where(
                TaskDep.workspace_id == project.workspace_id,
                TaskDep.task_id.in_(task_ids),
            )
        ).scalars().all()
        checks = db.session.execute(
            db.select(ChecklistItem).where(
                ChecklistItem.workspace_id == project.workspace_id,
                ChecklistItem.task_id.in_(task_ids),
            ).order_by(ChecklistItem.sort_order.is_(None), ChecklistItem.id)
        ).scalars().all()
        assignments = db.session.execute(
            db.select(Assignment).where(
                Assignment.workspace_id == project.workspace_id,
                Assignment.task_id.in_(task_ids),
            ).order_by(Assignment.id.desc())
        ).scalars().all()
    tasks_by_id = {t.id: t for t in tasks}
    blocked_ids = {t.id for t in tasks if is_blocked(t, tasks_by_id, deps)}
    calendar = {}
    for task in tasks:
        if task.due_date:
            calendar.setdefault(task.due_date.isoformat(), []).append(("task", task))
    for ms in milestones:
        if ms.due_date:
            calendar.setdefault(ms.due_date.isoformat(), []).append(("milestone", ms))
    timeline = []
    for ms in milestones:
        timeline.append({"kind": "milestone", "name": ms.name, "date": ms.due_date, "status": ms.status})
    for task in tasks:
        timeline.append({"kind": "task", "name": task.title, "date": task.due_date, "status": task.status,
                         "id": task.id})
    timeline.sort(key=lambda row: (row["date"] is None, row["date"] or today, row["kind"], row["name"]))
    hours_planned = progress["hours_planned"]
    hours_used = progress["hours_used"]
    remaining_hours = max(0.0, hours_planned - hours_used)
    forecast = None
    if hours_planned and progress["percent_done"] < 100:
        forecast = remaining_hours
    return {
        "project": project,
        "progress": progress,
        "tasks": tasks,
        "board": board,
        "task_statuses": TASK_STATUSES,
        "milestones": milestones,
        "costs": costs,
        "budget": budget_snapshot(project, costs, today=today),
        "notes": notes,
        "deps": deps,
        "checklist": checks,
        "assignments": assignments,
        "blocked_ids": blocked_ids,
        "blockers": {t.id: unfinished_blockers(t, tasks_by_id, deps) for t in tasks},
        "calendar": calendar,
        "timeline": timeline,
        "remaining_hours": remaining_hours,
        "forecast_hours": forecast,
        "children": list(project.children or []),
        "subtasks": {t.id: [s for s in tasks if s.parent_id == t.id] for t in tasks},
    }
