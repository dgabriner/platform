"""Create a project, milestones, tasks, and planned costs from a named template."""
from datetime import date, timedelta

from platform_app.apps.projects.models.cost_item import CostItem
from platform_app.apps.projects.models.milestone import Milestone
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.apps.projects.models.task_dep import TaskDep
from platform_app.apps.projects.templates_lib import TEMPLATES
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id, ensure_default_workspace


def apply_template(slug: str, *, name: str | None = None, today: date | None = None) -> Project:
    spec = TEMPLATES.get(slug)
    if spec is None:
        raise ValueError("unknown template")
    today = today or date.today()
    ws = current_workspace_id() or ensure_default_workspace().id
    project = Project(
        workspace_id=ws,
        name=(name or spec["name"])[:200],
        area=spec["area"],
        status="active",
        kind=spec["kind"],
        budget=spec["budget"],
        contingency=spec["contingency"],
        budget_spent=0.0,
        health="on_track",
        description=f"Created from template {slug}.",
        target_date=today + timedelta(days=spec["milestones"][-1][1]),
    )
    db.session.add(project)
    db.session.flush()
    milestones = {}
    for order, (ms_name, offset) in enumerate(spec["milestones"], start=1):
        row = Milestone(
            workspace_id=ws, project_id=project.id, name=ms_name, status="todo",
            due_date=today + timedelta(days=offset), sort_order=order,
        )
        db.session.add(row)
        db.session.flush()
        milestones[ms_name] = row
    recurrence = spec.get("recurrence") or "none"
    previous = None
    for title, priority_rank, hours, ms_name in spec["tasks"]:
        priority = "high" if priority_rank == 0 else ("normal" if priority_rank == 1 else "low")
        task = Task(
            workspace_id=ws, project_id=project.id, title=title, status="todo",
            priority=priority, estimate_hours=hours, recurrence=recurrence,
            milestone_id=milestones[ms_name].id,
            due_date=milestones[ms_name].due_date,
        )
        db.session.add(task)
        db.session.flush()
        if previous is not None and previous.milestone_id == task.milestone_id:
            db.session.add(TaskDep(workspace_id=ws, task_id=task.id, depends_on_id=previous.id))
        previous = task
    for title, spend_kind, category, amount in spec["costs"]:
        db.session.add(CostItem(
            workspace_id=ws, project_id=project.id, title=title, spend_kind=spend_kind,
            category=category, amount=amount,
        ))
    return project
