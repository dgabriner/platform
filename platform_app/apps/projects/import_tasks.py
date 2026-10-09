"""CSV import of existing tasks.

Columns (header names are matched after lowercasing and turning spaces into underscores):
title (required), area, project, due_date, priority, status.

A blank project becomes "Inbox". A blank area leaves the project's area as it is
(new projects get no area). Re-import upserts on project name plus title in the
current workspace: the same file does not create a second copy. The last row for
a title in one file wins. An unknown column is ignored. A bad row is skipped.
"""
import csv
import io
import re
from datetime import date

from platform_app.apps.projects import DEFAULT_PROJECT, PRIORITIES, TASK_STATUSES
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

REQUIRED = ("title",)
OPTIONAL = ("area", "project", "due_date", "priority", "status")
ALLOWED = set(REQUIRED) | set(OPTIONAL)

MAX_UPLOAD_BYTES = 256 * 1024
MAX_IMPORT_ROWS = 500


class ImportLimitError(ValueError):
    """Hard reject for size or row caps. The message is safe to flash."""


def decode_upload(raw: bytes) -> str:
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ImportLimitError(
            f"CSV too large (max {MAX_UPLOAD_BYTES // 1024} KiB; got {len(raw)} bytes)"
        )
    return raw.decode("utf-8")


def _norm_header(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (name or "").strip().lower()).strip("_")


def _cell(row: dict, key: str) -> str:
    raw = row.get(key)
    if raw is None:
        return ""
    return str(raw).strip()


def parse_tasks_csv(text: str) -> tuple[list[dict], list[str]]:
    """Return (row dicts, error messages). Does not touch the database."""
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(text))
    try:
        if not reader.fieldnames:
            return [], ["CSV has no header row"]
        raw_rows = list(reader)
    except csv.Error as exc:
        return [], [f"CSV could not be read: {exc}"]
    headers = [_norm_header(h) for h in reader.fieldnames if h and h.strip()]
    missing = [c for c in REQUIRED if c not in headers]
    if missing:
        return [], [f"missing required column(s): {', '.join(missing)}"]
    unknown = [h for h in headers if h not in ALLOWED]
    if len(raw_rows) > MAX_IMPORT_ROWS:
        raise ImportLimitError(f"too many rows (max {MAX_IMPORT_ROWS}; got {len(raw_rows)})")
    rows, errors = [], []
    for i, raw in enumerate(raw_rows, start=2):
        raw = {_norm_header(k): v for k, v in raw.items() if k}
        title = _cell(raw, "title")
        if not title:
            errors.append(f"line {i}: title is required")
            continue
        priority = (_cell(raw, "priority") or "normal").lower()
        status = (_cell(raw, "status") or "todo").lower()
        if priority not in PRIORITIES:
            errors.append(f"line {i}: priority must be {', '.join(PRIORITIES)}")
            continue
        if status not in TASK_STATUSES:
            errors.append(f"line {i}: status must be {', '.join(TASK_STATUSES)}")
            continue
        due_raw = _cell(raw, "due_date")
        try:
            due = date.fromisoformat(due_raw) if due_raw else None
        except ValueError:
            errors.append(f"line {i}: due_date must be YYYY-MM-DD")
            continue
        area = _cell(raw, "area")
        project = _cell(raw, "project") or DEFAULT_PROJECT
        rows.append({
            "title": title[:200],
            "area": area[:80] or None,
            "project": project[:200],
            "due_date": due,
            "priority": priority,
            "status": status,
        })
    if unknown:
        errors.append(f"ignored unknown column(s): {', '.join(sorted(set(unknown)))}")
    return rows, errors


def import_tasks_csv(text: str, *, commit: bool = True) -> dict:
    """Parse and upsert tasks into the current workspace."""
    parsed, errors = parse_tasks_csv(text)
    ws_id = current_workspace_id()
    projects = {
        p.name: p
        for p in db.session.execute(Project.scoped().order_by(Project.id)).scalars()
    }
    tasks = {
        (t.project_id, t.title): t
        for t in db.session.execute(Task.scoped().order_by(Task.id)).scalars()
    }
    added = updated = 0
    for row in parsed:
        project = projects.get(row["project"])
        if project is None:
            project = Project(
                workspace_id=ws_id, name=row["project"], status="active", area=row["area"],
            )
            db.session.add(project)
            db.session.flush()
            projects[project.name] = project
        elif row["area"]:
            project.area = row["area"]
        key = (project.id, row["title"])
        task = tasks.get(key)
        if task is None:
            task = Task(
                workspace_id=ws_id, project_id=project.id, title=row["title"],
                status=row["status"], priority=row["priority"], due_date=row["due_date"],
            )
            db.session.add(task)
            db.session.flush()
            tasks[key] = task
            added += 1
        else:
            task.status = row["status"]
            task.priority = row["priority"]
            task.due_date = row["due_date"]
            updated += 1
    if commit:
        db.session.commit()
    return {"added": added, "updated": updated, "errors": errors}
