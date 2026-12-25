"""Example operating projects for make demo. flask seed stays on the original two fake rows."""
from datetime import date, timedelta

from platform_app.apps.projects.apply_template import apply_template
from platform_app.apps.projects.models.assignment import Assignment
from platform_app.apps.projects.models.note import Note
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.core.extensions import db
from platform_app.core.workspaces import ensure_default_workspace

FAKE = "Fake example row from flask seed. Replace with real data."
DEMOS = (
    ("farm-infrastructure", "Example farm irrigation (fake)"),
    ("equipment-procurement", "Example bakery equipment acquisition (fake)"),
    ("property-renovation", "Example property renovation (fake)"),
    ("software-development", "Example software development (fake)"),
)


def seed_os_demo(*, today: date | None = None) -> int:
    """Add the four demonstration projects once. Returns how many projects were created."""
    today = today or date.today()
    ws = ensure_default_workspace()
    created = 0
    for slug, name in DEMOS:
        exists = db.session.execute(
            db.select(Project.id).where(Project.workspace_id == ws.id, Project.name == name)
        ).first()
        if exists:
            continue
        project = apply_template(slug, name=name, today=today)
        project.description = FAKE
        project.budget_spent = 0.0
        created += 1
        tasks = db.session.execute(
            db.select(Task).where(Task.project_id == project.id).order_by(Task.id)
        ).scalars().all()
        if tasks:
            first = tasks[0]
            first.status = "doing"
            first.hours_spent = 1.0
            first.assignee = "Danny"
            if len(tasks) > 1:
                tasks[1].due_date = today - timedelta(days=1)
                tasks[1].priority = "high"
            db.session.add(Note(
                workspace_id=ws.id, project_id=project.id, task_id=first.id,
                title=f"Decision: proceed with {project.name}",
                kind="decision", status="pending",
                body="Example decision awaiting approval. " + FAKE,
            ))
            db.session.add(Note(
                workspace_id=ws.id, project_id=project.id,
                title=f"Research note for {project.name}",
                kind="research", status="open",
                body="Example finding that can become a task. " + FAKE,
            ))
            db.session.add(Assignment(
                workspace_id=ws.id, task_id=first.id,
                title=f"Draft notes for {first.title}",
                spec="Read the task and draft a short note. Do not spend, deploy, or contact anyone.",
                status="review",
                allowed_actions="read_task,draft_note,attach_artifact",
                acceptance="A human reviews the note before it is kept.",
                required_inputs="Task title and notes",
                output_ref="example://draft-note",
            ))
    return created
