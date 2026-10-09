"""Overdue-task card for the home dashboard."""
from flask import url_for

from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.apps.projects.progress import projects_by_urgency
from platform_app.core.example import looks_like_example
from platform_app.core.extensions import db
from platform_app.core.home_cards import card


def build_home_card(user):
    href = url_for("projects.home")
    projects = db.session.execute(Project.scoped().limit(200)).scalars().all()
    if not projects:
        return card("projects", "Projects", href, "No projects yet",
                    "Add a project to track tasks and budget.", empty=True)
    tasks = db.session.execute(Task.scoped().limit(500)).scalars().all()
    by_project = {}
    for task in tasks:
        by_project.setdefault(task.project_id, []).append(task)
    overdue = sum(row["overdue_count"] for row in projects_by_urgency(projects, by_project))
    example = any(looks_like_example(p.name, p.description) for p in projects)
    noun = "project" if len(projects) == 1 else "projects"
    detail = f"{len(projects)} {noun}"
    if example:
        detail += ". Example projects from the demo seed."
    metric = f"{overdue} overdue" if overdue else "On track"
    return card("projects", "Projects", href, metric, detail, example=example)
