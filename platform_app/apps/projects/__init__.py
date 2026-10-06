"""Project Builder (projects app).

Plan things to build (home and land projects, maker builds, software). The shell has two
workspace-scoped tables: projects (pb_projects) and tasks (pb_tasks, each in a project of the same
workspace). Milestones, dependencies, materials and budgets come later. See README.md.
"""
from platform_app.core.manifest import AppManifest, NavItem

APP = AppManifest(
    name="projects",
    title="Project Builder",
    description="Plan things to build: projects, tasks, and later materials, budgets and timelines.",
    nav=[NavItem("Projects", "projects.home", login_required=True)],
    home_endpoint="projects.home",
    order=150,
    table_prefix="pb_",
)

TASK_STATUSES = ("todo", "doing", "done")
FAKE_NOTE = "Fake example row from flask seed. Replace with real data."
# (name, status, budget, [(task title, status, estimate_hours)])
EXAMPLES = [
    ("Example Garden Shed (fake)", "active", 2500.0, [
        ("Example: pour footings (fake)", "done", 6.0),
        ("Example: frame walls (fake)", "doing", 12.0),
        ("Example: roof and trim (fake)", "todo", 10.0),
    ]),
    ("Example Well Pump Upgrade (fake)", "idea", None, [
        ("Example: get three quotes (fake)", "todo", 2.0),
    ]),
]


def seed():
    """Called by `flask seed` when the app is enabled: example projects with tasks in the default
    workspace, only if it has no projects yet (idempotent)."""
    from platform_app.apps.projects.models.project import Project
    from platform_app.apps.projects.models.task import Task
    from platform_app.core.extensions import db
    from platform_app.core.workspaces import ensure_default_workspace

    ws = ensure_default_workspace()
    if db.session.execute(db.select(Project.id).filter_by(workspace_id=ws.id).limit(1)).first():
        return
    for name, status, budget, tasks in EXAMPLES:
        p = Project(workspace_id=ws.id, name=name, status=status, budget=budget, description=FAKE_NOTE)
        db.session.add(p)
        for title, task_status, hours in tasks:
            db.session.add(Task(workspace_id=ws.id, project=p, title=title, status=task_status,
                                estimate_hours=hours, notes=FAKE_NOTE))
