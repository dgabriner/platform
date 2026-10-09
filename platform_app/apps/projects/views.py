"""Project Builder pages: projects and tasks; progress and budget tracking by urgency."""
from datetime import date

from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.apps.projects import DEFAULT_PROJECT, PRIORITIES, SUGGESTED_AREAS, TASK_STATUSES
from platform_app.apps.projects.inbox import buckets, group_by_area
from platform_app.apps.projects.import_tasks import MAX_IMPORT_ROWS, MAX_UPLOAD_BYTES
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.apps.projects.progress import projects_by_urgency
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    flash_error, flash_ok, form_str, htmx_redirect, optional_float, optional_int, parse_date,
    require_write,
)
from platform_app.core.workspaces import current_workspace_id
from platform_app.apps.projects import export as csv_export

bp = Blueprint("projects", __name__, url_prefix="/projects")

PROJECT_STATUSES = ("idea", "active", "done", "paused")


def _project_choices():
    rows = db.session.execute(Project.scoped().order_by(Project.name).limit(200)).scalars().all()
    return [(str(p.id), p.name) for p in rows]


def _parse_project():
    name = form_str("name", required=True)
    status = form_str("status") or "idea"
    if status not in PROJECT_STATUSES:
        raise ValueError("invalid status")
    description = form_str("description", max_len=5000)
    target_date = parse_date("target_date")
    budget = optional_float("budget")
    budget_spent = optional_float("budget_spent")
    area = form_str("area", max_len=80) if "area" in request.form else None
    return dict(name=name, status=status, description=description, target_date=target_date,
                budget=budget, budget_spent=budget_spent, area=area)


def _parse_task():
    project_id = optional_int("project_id")
    if project_id is None:
        raise ValueError("project_id is required")
    title = form_str("title", required=True)
    status = form_str("status") or "todo"
    if status not in TASK_STATUSES:
        raise ValueError("invalid status")
    priority = form_str("priority") or "normal"
    if priority not in PRIORITIES:
        raise ValueError("invalid priority")
    due_date = parse_date("due_date")
    estimate_hours = optional_float("estimate_hours")
    hours_spent = optional_float("hours_spent")
    notes = form_str("notes", max_len=5000)
    return dict(project_id=project_id, title=title, status=status, priority=priority, due_date=due_date,
                estimate_hours=estimate_hours, hours_spent=hours_spent, notes=notes)


@bp.get("/")
@requires_role("viewer")
def home():
    projects = db.session.execute(Project.scoped().order_by(Project.id).limit(200)).scalars().all()
    tasks = db.session.execute(Task.scoped().order_by(Task.due_date.is_(None), Task.due_date, Task.id)
                               .limit(500)).scalars().all()
    by_project = {}
    for t in tasks:
        by_project.setdefault(t.project_id, []).append(t)
    progress_rows = projects_by_urgency(projects, by_project, today=date.today())
    progress = {p.id: [0, 0] for p in projects}
    for t in tasks:
        if t.project_id in progress:
            progress[t.project_id][1] += 1
            progress[t.project_id][0] += t.status == "done"
    board = {s: [t for t in tasks if t.status == s] for s in TASK_STATUSES}
    today = date.today()
    task_buckets = buckets(tasks, today=today)
    focus = request.args.get("focus") or ""
    if focus not in task_buckets:
        focus = ""
    return render_template("projects/home.html", projects=projects, progress=progress, board=board,
                           progress_rows=progress_rows, today=today,
                           can_write=require_write(), project_choices=_project_choices(),
                           project_status_choices=[(s, s) for s in PROJECT_STATUSES],
                           task_status_choices=[(s, s) for s in TASK_STATUSES],
                           priority_choices=[(p, p) for p in PRIORITIES],
                           suggested_areas=SUGGESTED_AREAS,
                           area_groups=group_by_area(projects),
                           task_buckets=task_buckets, focus=focus,
                           focus_tasks=task_buckets.get(focus, []),
                           import_max_kib=MAX_UPLOAD_BYTES // 1024,
                           import_max_rows=MAX_IMPORT_ROWS)


@bp.post("/projects")
@requires_role("member")
def create_project():
    try:
        data = _parse_project()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("projects.home"))
    obj = Project(**data, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok(f"Added project {obj.name}.")
    return htmx_redirect(url_for("projects.home"))


@bp.get("/<int:item_id>")
@requires_role("viewer")
def detail(item_id):
    """One project: fields, progress/budget, kanban columns for its tasks."""
    from platform_app.apps.projects.detail import project_detail
    obj = Project.get_scoped_or_404(item_id, f"Project {item_id} not found")
    return render_template("projects/detail.html", d=project_detail(obj), today=date.today())


@bp.post("/projects/<int:item_id>/delete")
@requires_role("member")
def delete_project(item_id):
    obj = Project.get_scoped_or_404(item_id, f"Project {item_id} not found")
    name = obj.name
    db.session.delete(obj)
    db.session.commit()
    flash_ok(f"Deleted {name}.")
    if request.headers.get("HX-Request", "").lower() == "true":
        return "", 200
    return redirect(url_for("projects.home"))


@bp.post("/tasks")
@requires_role("member")
def create_task():
    try:
        data = _parse_task()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("projects.home"))
    project = db.session.execute(Project.scoped().where(Project.id == data["project_id"])).scalar()
    if project is None:
        flash_error("Project not found in this workspace.")
        return redirect(url_for("projects.home"))
    obj = Task(**data, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok(f"Added task {obj.title}.")
    return htmx_redirect(url_for("projects.home"))


@bp.post("/tasks/<int:item_id>/toggle")
@requires_role("member")
def toggle_task(item_id):
    """Toggle a task between done and todo."""
    obj = Task.get_scoped_or_404(item_id, f"Task {item_id} not found")
    obj.status = "todo" if obj.status == "done" else "done"
    db.session.commit()
    flash_ok(f"Marked {obj.title} as {obj.status}.")
    return htmx_redirect(url_for("projects.home"))


@bp.post("/tasks/<int:item_id>/delete")
@requires_role("member")
def delete_task(item_id):
    obj = Task.get_scoped_or_404(item_id, f"Task {item_id} not found")
    title = obj.title
    db.session.delete(obj)
    db.session.commit()
    flash_ok(f"Deleted {title}.")
    if request.headers.get("HX-Request", "").lower() == "true":
        return "", 200
    return redirect(url_for("projects.home"))


def _project_for_quick(name: str, area: str | None) -> Project:
    """Find a project by name in this workspace, or create an active one."""
    name = (name or DEFAULT_PROJECT).strip()[:200] or DEFAULT_PROJECT
    row = db.session.execute(Project.scoped().where(Project.name == name)).scalar()
    if row is None:
        row = Project(workspace_id=current_workspace_id(), name=name, status="active", area=area)
        db.session.add(row)
        db.session.flush()
    elif area and not row.area:
        row.area = area
    return row


@bp.post("/quick")
@requires_role("member")
def quick_add():
    """Add a task from a title. Area and project are created when they are new."""
    try:
        title = form_str("title", required=True)
        priority = form_str("priority") or "normal"
        status = form_str("status") or "todo"
        if priority not in PRIORITIES:
            raise ValueError("invalid priority")
        if status not in TASK_STATUSES:
            raise ValueError("invalid status")
        due_date = parse_date("due_date")
        area = form_str("area", max_len=80)
        project_name = form_str("project") or DEFAULT_PROJECT
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("projects.home"))
    project = _project_for_quick(project_name, area)
    task = Task(workspace_id=current_workspace_id(), project_id=project.id, title=title,
                status=status, priority=priority, due_date=due_date)
    db.session.add(task)
    db.session.commit()
    flash_ok(f"Added {task.title} to {project.name}.")
    return htmx_redirect(url_for("projects.home"))


@bp.post("/tasks/import")
@requires_role("member")
def import_tasks():
    """Upload a task CSV: title, area, project, due_date, priority, status."""
    from platform_app.apps.projects.import_tasks import ImportLimitError, decode_upload, import_tasks_csv
    f = request.files.get("file")
    if f is None or not f.filename:
        flash_error("Choose a CSV file to import")
        return redirect(url_for("projects.home"))
    try:
        result = import_tasks_csv(decode_upload(f.read()))
    except ImportLimitError as exc:
        flash_error(str(exc))
        return redirect(url_for("projects.home")), 400
    except UnicodeDecodeError:
        flash_error("CSV must be UTF-8")
        return redirect(url_for("projects.home"))
    parts = []
    if result["added"]:
        parts.append(f"{result['added']} added")
    if result["updated"]:
        parts.append(f"{result['updated']} updated")
    if parts:
        flash_ok("Import complete: " + ", ".join(parts) + ".")
    if result["errors"]:
        flash_error("; ".join(result["errors"][:5]))
    return redirect(url_for("projects.home"))


@bp.get("/projects/export")
@requires_role("viewer")
def export_csv():
    """Download the projects of the current workspace as CSV (any member role)."""
    return csv_export.csv_response()
