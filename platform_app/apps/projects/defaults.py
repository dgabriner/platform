"""Inbox defaults so a task, milestone, or cost can be filed before a project is named."""
from platform_app.apps.projects import DEFAULT_PROJECT
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

INBOX_TASK = "Inbox capture"


def inbox_project() -> Project:
    row = db.session.execute(Project.scoped().where(Project.name == DEFAULT_PROJECT)).scalar()
    if row is None:
        row = Project(workspace_id=current_workspace_id(), name=DEFAULT_PROJECT, status="active")
        db.session.add(row)
        db.session.flush()
    return row


def inbox_task() -> Task:
    project = inbox_project()
    row = db.session.execute(
        Task.scoped().where(Task.project_id == project.id, Task.title == INBOX_TASK)
    ).scalar()
    if row is None:
        row = Task(workspace_id=current_workspace_id(), project_id=project.id, title=INBOX_TASK,
                   status="todo")
        db.session.add(row)
        db.session.flush()
    return row
