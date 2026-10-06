"""Project Builder pages. Every page reads only the current workspace's rows."""
from flask import Blueprint, render_template

from platform_app.apps.projects import TASK_STATUSES
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db

bp = Blueprint("projects", __name__, url_prefix="/projects")


@bp.get("/")
@requires_role("viewer")
def home():
    projects = db.session.execute(Project.scoped().order_by(Project.id).limit(200)).scalars().all()
    tasks = db.session.execute(Task.scoped().order_by(Task.due_date.is_(None), Task.due_date, Task.id)
                               .limit(500)).scalars().all()
    progress = {p.id: [0, 0] for p in projects}  # project id -> [done, total]
    for t in tasks:
        if t.project_id in progress:
            progress[t.project_id][1] += 1
            progress[t.project_id][0] += t.status == "done"
    board = {s: [t for t in tasks if t.status == s] for s in TASK_STATUSES}
    return render_template("projects/home.html", projects=projects, progress=progress, board=board)
