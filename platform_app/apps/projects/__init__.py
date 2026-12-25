"""Project Builder (projects app).

Plan things to build (home and land projects, maker builds, software). The shell has two
workspace-scoped tables: projects (pb_projects) and tasks (pb_tasks, each in a project of the same
workspace). See README.md.
"""
from platform_app.core.manifest import AppManifest, NavItem

APP = AppManifest(
    name="projects",
    title="Project Builder",
    description="Today, projects, tasks, costs, decisions, and reviewable agent assignments.",
    nav=[
        NavItem("Today", "projects.home", login_required=True),
        NavItem("Weekly", "projects.weekly", login_required=True),
        NavItem("Templates", "projects.templates_page", login_required=True),
    ],
    home_endpoint="projects.home",
    order=150,
    table_prefix="pb_",
)

TASK_STATUSES = ("todo", "doing", "blocked", "done")
PRIORITIES = ("low", "normal", "high")
PROJECT_KINDS = ("project", "program")
PROJECT_HEALTH = ("on_track", "at_risk", "blocked")
RECURRENCE = ("none", "daily", "weekly", "monthly")
# Labels Danny already uses. Free text is allowed; these are the suggested areas.
SUGGESTED_AREAS = (
    "SF/LV",
    "SF State",
    "Farm Land & Real Estate",
    "Personal",
    "Technology",
    "Bakery",
    "Farm",
    "Construction",
    "Academic",
    "Consulting",
)
DUE_SOON_DAYS = 7
STALE_DAYS = 14
DEFAULT_PROJECT = "Inbox"
FAKE_NOTE = "Fake example row from flask seed. Replace with real data."
# (name, status, budget, budget_spent, target_offset_days,
#  [(title, status, estimate_hours, hours_spent, due_offset_days)])
EXAMPLES = [
    ("Example Garden Shed (fake)", "active", 2500.0, 900.0, 14, [
        ("Example: pour footings (fake)", "done", 6.0, 6.5, -3),
        ("Example: frame walls (fake)", "doing", 12.0, 4.0, 2),
        ("Example: roof and trim (fake)", "todo", 10.0, 0.0, 10),
    ]),
    ("Example Well Pump Upgrade (fake)", "idea", 1200.0, 0.0, 45, [
        ("Example: get three quotes (fake)", "todo", 2.0, 0.0, -1),
    ]),
]


def seed():
    """Called by `flask seed` when the app is enabled: example projects with tasks (due dates,
    hours spent, budget spent) in the default workspace, only if it has no projects yet."""
    from datetime import date, timedelta

    from platform_app.apps.projects.models.project import Project
    from platform_app.apps.projects.models.task import Task
    from platform_app.core.extensions import db
    from platform_app.core.workspaces import ensure_default_workspace

    ws = ensure_default_workspace()
    if db.session.execute(db.select(Project.id).filter_by(workspace_id=ws.id).limit(1)).first():
        return
    today = date.today()
    for name, status, budget, spent, target_off, tasks in EXAMPLES:
        p = Project(workspace_id=ws.id, name=name, status=status, budget=budget,
                    budget_spent=spent, target_date=today + timedelta(days=target_off),
                    description=FAKE_NOTE)
        db.session.add(p)
        for title, task_status, hours, spent_h, due_off in tasks:
            db.session.add(Task(
                workspace_id=ws.id, project=p, title=title, status=task_status,
                estimate_hours=hours, hours_spent=spent_h,
                due_date=today + timedelta(days=due_off), notes=FAKE_NOTE))


def home_summary(user):
    """Card for /home. Imported lazily so package load does not pull the card module."""
    from platform_app.apps.projects.home_card import build_home_card
    return build_home_card(user)
