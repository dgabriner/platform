"""CSV import of existing tasks, on the core importer.

Columns (header names are matched after lowercasing and turning spaces into underscores):
title (required), area, project, due_date, priority, status.

A blank project becomes "Inbox". A blank area leaves the project's area as it is
(new projects get no area). Re-import upserts on project name plus title in the
current workspace: the same file does not create a second copy. The last row for
a title in one file wins. An unknown column is ignored. A bad row is skipped.
"""
from datetime import date

from platform_app.apps.projects import DEFAULT_PROJECT, PRIORITIES, TASK_STATUSES
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.core.extensions import db
from platform_app.core.imports import Field, ImportLimitError, CsvImporter, register_importer
from platform_app.core.workspaces import current_workspace_id

__all__ = [
    "ImportLimitError", "MAX_UPLOAD_BYTES", "MAX_IMPORT_ROWS", "decode_upload",
    "parse_tasks_csv", "import_tasks_csv", "tasks_importer",
]

MAX_UPLOAD_BYTES = 256 * 1024
MAX_IMPORT_ROWS = 500


def _title(raw):
    if not raw:
        raise ValueError("title is required")
    return raw[:200]


def _area(raw):
    return raw[:80] or None


def _project(raw):
    return (raw or DEFAULT_PROJECT)[:200]


def _due(raw):
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValueError("due_date must be YYYY-MM-DD") from None


def _priority(raw):
    value = (raw or "normal").lower()
    if value not in PRIORITIES:
        raise ValueError(f"priority must be {', '.join(PRIORITIES)}")
    return value


def _status(raw):
    value = (raw or "todo").lower()
    if value not in TASK_STATUSES:
        raise ValueError(f"status must be {', '.join(TASK_STATUSES)}")
    return value


class TaskImporter(CsvImporter):
    app = "projects"
    label = "tasks"
    max_bytes = MAX_UPLOAD_BYTES
    max_rows = MAX_IMPORT_ROWS
    columns = ("title", "area", "project", "due_date", "priority", "status")
    # Check order matches the previous importer: title, priority, status, then due date.
    fields = (
        Field("title", required=True, parser=_title),
        Field("priority", parser=_priority),
        Field("status", parser=_status),
        Field("due_date", parser=_due),
        Field("area", parser=_area),
        Field("project", parser=_project),
    )

    def apply(self, rows):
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
        created, updated_rows = [], []
        for row in rows:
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
            preview = {"line": row["line"], "title": row["title"], "project": row["project"]}
            if task is None:
                task = Task(
                    workspace_id=ws_id, project_id=project.id, title=row["title"],
                    status=row["status"], priority=row["priority"], due_date=row["due_date"],
                )
                db.session.add(task)
                db.session.flush()
                tasks[key] = task
                added += 1
                created.append(preview)
            else:
                task.status = row["status"]
                task.priority = row["priority"]
                task.due_date = row["due_date"]
                updated += 1
                updated_rows.append(preview)
        return {"added": added, "updated": updated, "created": created, "updated_rows": updated_rows}


tasks_importer = TaskImporter()
register_importer(tasks_importer)


def decode_upload(raw: bytes) -> str:
    return tasks_importer.decode(raw)


def parse_tasks_csv(text: str):
    """Return (row dicts, error messages). Does not touch the database."""
    rows, errors, _skipped = tasks_importer.parse(text)
    return [{k: v for k, v in row.items() if k != "line"} for row in rows], errors


def import_tasks_csv(text: str, *, commit: bool = True, dry_run: bool = False) -> dict:
    """Parse and upsert tasks into the current workspace."""
    return tasks_importer.run(text, commit=commit, dry_run=dry_run)
