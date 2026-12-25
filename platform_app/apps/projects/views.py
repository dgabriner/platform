"""Project Builder pages: projects and tasks; progress and budget tracking by urgency."""
from datetime import date

from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.apps.projects import (
    DEFAULT_PROJECT, PRIORITIES, PROJECT_HEALTH, PROJECT_KINDS, RECURRENCE, SUGGESTED_AREAS,
    TASK_STATUSES,
)
from platform_app.apps.projects.apply_template import apply_template
from platform_app.apps.projects.command import build_today
from platform_app.apps.projects.defaults import inbox_project
from platform_app.apps.projects.guard import assert_safe_assignment
from platform_app.apps.projects.hierarchy import add_dependency
from platform_app.apps.projects.inbox import buckets, group_by_area
from platform_app.apps.projects.import_tasks import MAX_IMPORT_ROWS, MAX_UPLOAD_BYTES, tasks_importer
from platform_app.apps.projects.templates_lib import TEMPLATES, template_choices
from platform_app.apps.projects.weekly import weekly_review
from platform_app.core.imports import receive_upload, template_response
from platform_app.apps.projects.models.assignment import Assignment
from platform_app.apps.projects.models.checklist_item import ChecklistItem
from platform_app.apps.projects.models.cost_item import CostItem
from platform_app.apps.projects.models.milestone import Milestone
from platform_app.apps.projects.models.note import Note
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
    kind = form_str("kind") or "project"
    if kind not in PROJECT_KINDS:
        raise ValueError("invalid kind")
    health = form_str("health")
    if health and health not in PROJECT_HEALTH:
        raise ValueError("invalid health")
    parent_id = optional_int("parent_id")
    goal_id = optional_int("goal_id")
    contingency = optional_float("contingency")
    owner_name = form_str("owner_name", max_len=120)
    return dict(name=name, status=status, description=description, target_date=target_date,
                budget=budget, budget_spent=budget_spent, area=area, kind=kind, health=health,
                parent_id=parent_id, goal_id=goal_id, contingency=contingency, owner_name=owner_name)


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
    parent_id = optional_int("parent_id")
    milestone_id = optional_int("milestone_id")
    assignee = form_str("assignee", max_len=120)
    recurrence = form_str("recurrence") or "none"
    if recurrence not in RECURRENCE:
        raise ValueError("invalid recurrence")
    blocked_reason = form_str("blocked_reason", max_len=300)
    source_app = form_str("source_app", max_len=40)
    source_ref = form_str("source_ref", max_len=120)
    return dict(project_id=project_id, title=title, status=status, priority=priority, due_date=due_date,
                estimate_hours=estimate_hours, hours_spent=hours_spent, notes=notes,
                parent_id=parent_id, milestone_id=milestone_id, assignee=assignee,
                recurrence=recurrence, blocked_reason=blocked_reason, source_app=source_app,
                source_ref=source_ref)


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
    top_level = [t for t in tasks if t.parent_id is None]
    board = {s: [t for t in top_level if t.status == s] for s in TASK_STATUSES}
    today = date.today()
    task_buckets = buckets(tasks, today=today)
    focus = request.args.get("focus") or ""
    if focus not in task_buckets:
        focus = ""
    command = build_today(today=today)
    return render_template("projects/home.html", projects=projects, progress=progress, board=board,
                           progress_rows=progress_rows, today=today, command=command,
                           can_write=require_write(), project_choices=_project_choices(),
                           project_status_choices=[(s, s) for s in PROJECT_STATUSES],
                           task_status_choices=[(s, s) for s in TASK_STATUSES],
                           priority_choices=[(p, p) for p in PRIORITIES],
                           suggested_areas=SUGGESTED_AREAS,
                           area_groups=group_by_area(projects),
                           task_buckets=task_buckets, focus=focus,
                           focus_tasks=task_buckets.get(focus, []),
                           import_max_kib=MAX_UPLOAD_BYTES // 1024,
                           import_max_rows=MAX_IMPORT_ROWS,
                           template_choices=template_choices())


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
    view = request.args.get("view") or "kanban"
    if view not in ("list", "kanban", "calendar", "milestones", "timeline"):
        view = "kanban"
    return render_template("projects/detail.html", d=project_detail(obj), today=date.today(),
                           view=view, can_write=require_write(),
                           task_status_choices=[(s, s) for s in TASK_STATUSES],
                           priority_choices=[(p, p) for p in PRIORITIES],
                           recurrence_choices=[(r, r) for r in RECURRENCE])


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
    """Upload a task CSV: title, area, project, due_date, priority, status.

    ``dry_run=1`` renders a preview and does not write.
    """
    return receive_upload(tasks_importer, redirect_endpoint="projects.home")


@bp.get("/tasks/import/template")
@requires_role("viewer")
def import_tasks_template():
    """CSV header row for the task importer."""
    return template_response(tasks_importer)


@bp.get("/projects/export")
@requires_role("viewer")
def export_csv():
    """Download the projects of the current workspace as CSV (any member role)."""
    return csv_export.csv_response()


def _task_or_404(item_id):
    return Task.get_scoped_or_404(item_id, f"Task {item_id} not found")


@bp.get("/weekly")
@requires_role("viewer")
def weekly():
    return render_template("projects/weekly.html", review=weekly_review(today=date.today()),
                           can_write=require_write())


@bp.get("/templates")
@requires_role("viewer")
def templates_page():
    return render_template("projects/templates.html", templates=TEMPLATES,
                           choices=template_choices(), can_write=require_write())


@bp.post("/templates/<slug>")
@requires_role("member")
def apply_template_page(slug):
    try:
        name = form_str("name")
        project = apply_template(slug, name=name)
        db.session.commit()
    except (ValueError, TypeError) as exc:
        db.session.rollback()
        flash_error(str(exc))
        return redirect(url_for("projects.templates_page"))
    flash_ok(f"Created {project.name} from the template.")
    return htmx_redirect(url_for("projects.detail", item_id=project.id))


@bp.get("/tasks/<int:item_id>")
@requires_role("viewer")
def task_page(item_id):
    task = _task_or_404(item_id)
    checks = db.session.execute(
        ChecklistItem.scoped().where(ChecklistItem.task_id == task.id).order_by(ChecklistItem.id)
    ).scalars().all()
    notes = db.session.execute(
        Note.scoped().where(Note.task_id == task.id).order_by(Note.id.desc())
    ).scalars().all()
    assignments = db.session.execute(
        Assignment.scoped().where(Assignment.task_id == task.id).order_by(Assignment.id.desc())
    ).scalars().all()
    siblings = db.session.execute(
        Task.scoped().where(Task.project_id == task.project_id, Task.id != task.id).order_by(Task.title)
    ).scalars().all()
    milestones = db.session.execute(
        Milestone.scoped().where(Milestone.project_id == task.project_id).order_by(Milestone.id)
    ).scalars().all()
    return render_template(
        "projects/task.html", task=task, checks=checks, notes=notes, assignments=assignments,
        siblings=siblings, milestones=milestones, can_write=require_write(),
        task_status_choices=[(s, s) for s in TASK_STATUSES],
        priority_choices=[(p, p) for p in PRIORITIES],
        recurrence_choices=[(r, r) for r in RECURRENCE],
        project_choices=_project_choices(),
    )


@bp.post("/tasks/<int:item_id>/edit")
@requires_role("member")
def edit_task(item_id):
    task = _task_or_404(item_id)
    try:
        data = _parse_task()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("projects.task_page", item_id=item_id))
    project = db.session.execute(Project.scoped().where(Project.id == data["project_id"])).scalar()
    if project is None:
        flash_error("Project not found in this workspace.")
        return redirect(url_for("projects.task_page", item_id=item_id))
    for key, value in data.items():
        setattr(task, key, value)
    db.session.commit()
    flash_ok(f"Updated {task.title}.")
    return htmx_redirect(url_for("projects.task_page", item_id=task.id))


@bp.post("/tasks/<int:item_id>/subtasks")
@requires_role("member")
def add_subtask(item_id):
    parent = _task_or_404(item_id)
    try:
        title = form_str("title", required=True)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("projects.task_page", item_id=item_id))
    child = Task(workspace_id=current_workspace_id(), project_id=parent.project_id, parent_id=parent.id,
                 title=title, status="todo", priority=parent.priority)
    db.session.add(child)
    db.session.commit()
    flash_ok(f"Added subtask {child.title}.")
    return htmx_redirect(url_for("projects.task_page", item_id=parent.id))


@bp.post("/tasks/<int:item_id>/deps")
@requires_role("member")
def add_task_dep(item_id):
    task = _task_or_404(item_id)
    depends_on_id = optional_int("depends_on_id")
    other = db.session.execute(Task.scoped().where(Task.id == depends_on_id)).scalar() if depends_on_id else None
    if other is None:
        flash_error("Pick a task in this workspace to depend on.")
        return redirect(url_for("projects.task_page", item_id=item_id))
    try:
        add_dependency(task, other)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        flash_error(str(exc))
        return redirect(url_for("projects.task_page", item_id=item_id))
    flash_ok("Dependency added.")
    return htmx_redirect(url_for("projects.task_page", item_id=task.id))


@bp.post("/tasks/<int:item_id>/checklist")
@requires_role("member")
def add_checklist(item_id):
    task = _task_or_404(item_id)
    try:
        title = form_str("title", required=True)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("projects.task_page", item_id=item_id))
    db.session.add(ChecklistItem(workspace_id=current_workspace_id(), task_id=task.id, title=title, done=False))
    db.session.commit()
    flash_ok("Checklist item added.")
    return htmx_redirect(url_for("projects.task_page", item_id=task.id))


@bp.post("/checklist/<int:item_id>/toggle")
@requires_role("member")
def toggle_checklist(item_id):
    item = ChecklistItem.get_scoped_or_404(item_id, "Checklist item not found")
    item.done = not item.done
    db.session.commit()
    return htmx_redirect(url_for("projects.task_page", item_id=item.task_id))


@bp.post("/<int:item_id>/milestones")
@requires_role("member")
def add_milestone(item_id):
    project = Project.get_scoped_or_404(item_id, f"Project {item_id} not found")
    try:
        name = form_str("name", required=True)
        due_date = parse_date("due_date")
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("projects.detail", item_id=item_id))
    db.session.add(Milestone(workspace_id=current_workspace_id(), project_id=project.id, name=name,
                             status="todo", due_date=due_date))
    db.session.commit()
    flash_ok(f"Added milestone {name}.")
    return htmx_redirect(url_for("projects.detail", item_id=project.id, view="milestones"))


@bp.post("/<int:item_id>/costs")
@requires_role("member")
def add_cost(item_id):
    project = Project.get_scoped_or_404(item_id, f"Project {item_id} not found")
    try:
        title = form_str("title", required=True)
        spend_kind = form_str("spend_kind") or "planned"
        category = form_str("category") or "expense"
        amount = optional_float("amount")
        if amount is None:
            raise ValueError("amount is required")
        if spend_kind not in ("planned", "committed", "actual"):
            raise ValueError("invalid spend kind")
        if category not in ("expense", "purchase", "material", "labor", "vendor"):
            raise ValueError("invalid category")
        vendor = form_str("vendor")
        needed_by = parse_date("needed_by")
        paid_on = parse_date("paid_on")
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("projects.detail", item_id=item_id))
    db.session.add(CostItem(
        workspace_id=current_workspace_id(), project_id=project.id, title=title,
        spend_kind=spend_kind, category=category, amount=amount, vendor=vendor,
        needed_by=needed_by, paid_on=paid_on,
    ))
    if spend_kind == "actual":
        project.budget_spent = (project.budget_spent or 0) + amount
    db.session.commit()
    flash_ok(f"Added cost {title}.")
    return htmx_redirect(url_for("projects.detail", item_id=project.id))


@bp.post("/<int:item_id>/notes")
@requires_role("member")
def add_note(item_id):
    project = Project.get_scoped_or_404(item_id, f"Project {item_id} not found")
    try:
        title = form_str("title", required=True)
        kind = form_str("kind") or "research"
        status = form_str("status") or ("pending" if kind == "decision" else "open")
        body = form_str("body", max_len=5000)
        task_id = optional_int("task_id")
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("projects.detail", item_id=item_id))
    db.session.add(Note(
        workspace_id=current_workspace_id(), project_id=project.id, task_id=task_id,
        title=title, kind=kind, status=status, body=body,
    ))
    db.session.commit()
    flash_ok(f"Added note {title}.")
    return htmx_redirect(url_for("projects.detail", item_id=project.id))


@bp.post("/notes/<int:item_id>/to-task")
@requires_role("member")
def note_to_task(item_id):
    note = Note.get_scoped_or_404(item_id, "Note not found")
    project_id = note.project_id
    if project_id is None:
        project_id = inbox_project().id
    task = Task(workspace_id=current_workspace_id(), project_id=project_id, title=note.title,
                status="todo", notes=note.body)
    db.session.add(task)
    db.session.flush()
    note.task_id = task.id
    note.status = "done"
    db.session.commit()
    flash_ok(f"Created task {task.title}.")
    return htmx_redirect(url_for("projects.task_page", item_id=task.id))


@bp.post("/notes/<int:item_id>/decide")
@requires_role("member")
def decide_note(item_id):
    note = Note.get_scoped_or_404(item_id, "Note not found")
    status = form_str("status") or "approved"
    if status not in ("approved", "rejected"):
        flash_error("Decision must be approved or rejected.")
        return redirect(url_for("projects.home"))
    note.status = status
    db.session.commit()
    flash_ok(f"Decision {status}.")
    nxt = url_for("projects.detail", item_id=note.project_id) if note.project_id else url_for("projects.home")
    return htmx_redirect(nxt)


@bp.post("/tasks/<int:item_id>/assign")
@requires_role("member")
def assign_agent(item_id):
    task = _task_or_404(item_id)
    try:
        data = {
            "title": form_str("title", required=True),
            "spec": form_str("spec", required=True, max_len=5000),
            "required_inputs": form_str("required_inputs", max_len=5000),
            "allowed_actions": form_str("allowed_actions", max_len=5000),
            "acceptance": form_str("acceptance", max_len=5000),
            "status": "assigned",
        }
        data = assert_safe_assignment(data)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("projects.task_page", item_id=item_id))
    db.session.add(Assignment(workspace_id=current_workspace_id(), task_id=task.id, **data))
    db.session.commit()
    flash_ok("Assignment recorded for review. Nothing was run.")
    return htmx_redirect(url_for("projects.task_page", item_id=task.id))


@bp.post("/assignments/<int:item_id>/review")
@requires_role("member")
def review_assignment(item_id):
    row = Assignment.get_scoped_or_404(item_id, "Assignment not found")
    status = form_str("status") or "approved"
    if status not in ("approved", "rejected", "review", "failed"):
        flash_error("Review status must be approved, rejected, review, or failed.")
        return redirect(url_for("projects.home"))
    row.status = status
    note = form_str("output_ref", max_len=5000)
    if note:
        row.output_ref = note
    err = form_str("error_report", max_len=5000)
    if err:
        row.error_report = err
        row.retry_count = (row.retry_count or 0) + (1 if status == "failed" else 0)
    db.session.commit()
    flash_ok(f"Assignment marked {status}.")
    return htmx_redirect(url_for("projects.task_page", item_id=row.task_id))

