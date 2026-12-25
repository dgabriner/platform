"""Subtasks, templates, costs, notes, assignments, and demo seed."""
from datetime import date

from platform_app.apps.projects.apply_template import apply_template
from platform_app.apps.projects.costs import budget_snapshot
from platform_app.apps.projects.demo_os import DEMOS, seed_os_demo
from platform_app.apps.projects.guard import normalize_actions
from platform_app.apps.projects.models.cost_item import CostItem
from platform_app.apps.projects.models.note import Note
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.core.extensions import db
from platform_app.core.testing import make_row


def test_member_adds_subtask_and_opens_task_page(client, login, member):
    project = make_row(Project, name="Parent proj (fake)")
    task = make_row(Task, project_id=project.id, title="Parent task (fake)")
    login(member)
    r = client.post(f"/projects/tasks/{task.id}/subtasks", data={"title": "Child (fake)"},
                    follow_redirects=True)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Child (fake)" in html and 'data-row="subtask"' in html
    child = db.session.execute(db.select(Task).where(Task.title == "Child (fake)")).scalar_one()
    assert child.parent_id == task.id


def test_apply_farm_template_creates_milestones(app, db):
    with app.test_request_context("/"):
        project = apply_template("farm-infrastructure", today=date(2026, 12, 23))
        db.session.commit()
    assert project.name == "Farm infrastructure"
    assert len(project.milestones) == 3
    assert len(project.tasks) == 5
    assert project.area == "Farm"


def test_cost_snapshot_keeps_planned_apart_from_actual(app, db):
    project = make_row(Project, name="Cost (fake)", budget=1000.0, contingency=100.0, budget_spent=0)
    items = [
        make_row(CostItem, project_id=project.id, title="Pipe", spend_kind="planned",
                 category="material", amount=400.0, needed_by=date.today()),
        make_row(CostItem, project_id=project.id, title="Paid pump", spend_kind="actual",
                 category="purchase", amount=250.0, paid_on=date.today()),
        make_row(CostItem, project_id=project.id, title="Ordered valve", spend_kind="committed",
                 category="purchase", amount=80.0),
    ]
    snap = budget_snapshot(project, items, today=date.today())
    assert snap["planned"] == 400.0
    assert snap["actual"] == 250.0
    assert snap["committed"] == 80.0
    assert snap["variance"] == 750.0
    assert snap["upcoming"]


def test_research_note_becomes_task(client, login, member):
    project = make_row(Project, name="Notes (fake)")
    note = make_row(Note, project_id=project.id, title="Use drip line (fake)", kind="research",
                    status="open", body="Finding")
    login(member)
    r = client.post(f"/projects/notes/{note.id}/to-task", follow_redirects=True)
    assert r.status_code == 200
    task = db.session.execute(db.select(Task).where(Task.title == "Use drip line (fake)")).scalar_one()
    assert task.project_id == project.id
    assert "Use drip line (fake)" in r.get_data(as_text=True)


def test_assignment_rejects_spend_and_does_not_run(client, login, member):
    project = make_row(Project, name="Agent (fake)")
    task = make_row(Task, project_id=project.id, title="Write spec (fake)")
    login(member)
    denied = client.post(f"/projects/tasks/{task.id}/assign", data={
        "title": "Buy pump",
        "spec": "Spend money on a pump",
        "allowed_actions": "spend,deploy",
    }, follow_redirects=True)
    assert "cannot include" in denied.get_data(as_text=True)
    ok = client.post(f"/projects/tasks/{task.id}/assign", data={
        "title": "Draft note",
        "spec": "Read the task and draft a note",
        "allowed_actions": "read_task,draft_note",
        "acceptance": "Human reviews the note",
    }, follow_redirects=True)
    html = ok.get_data(as_text=True)
    assert "Nothing was run" in html
    assert "Draft note" in html
    try:
        normalize_actions("contact vendor")
        raise AssertionError("expected forbidden action")
    except ValueError as exc:
        assert "contact" in str(exc)


def test_os_demo_seed_adds_four_projects_once(app, db):
    from platform_app.apps.projects import seed
    seed()
    db.session.commit()
    first = seed_os_demo(today=date(2026, 12, 23))
    db.session.commit()
    second = seed_os_demo(today=date(2026, 12, 23))
    db.session.commit()
    assert first == 4 and second == 0
    names = {p.name for p in db.session.execute(db.select(Project)).scalars()}
    for _slug, name in DEMOS:
        assert name in names
    assert "Example Garden Shed (fake)" in names


def test_project_views_and_weekly_pages(client, login, viewer):
    project = make_row(Project, name="Views (fake)", status="active")
    make_row(Task, project_id=project.id, title="View task (fake)", due_date=date.today())
    login(viewer)
    for view in ("list", "kanban", "calendar", "milestones", "timeline"):
        html = client.get(f"/projects/{project.id}?view={view}").get_data(as_text=True)
        assert f'data-project-detail="{project.id}"' in html
    weekly = client.get("/projects/weekly")
    assert weekly.status_code == 200 and "Weekly review" in weekly.get_data(as_text=True)
    templates = client.get("/projects/templates")
    assert templates.status_code == 200 and 'data-template="farm-infrastructure"' in templates.get_data(as_text=True)


def test_source_ref_roundtrip(client, member, token_for):
    project = make_row(Project, name="Source (fake)")
    headers = token_for(member)
    r = client.post("/api/v1/tasks", json={
        "project_id": project.id, "title": "Closing date",
        "source_app": "realestate", "source_ref": "closing:184",
    }, headers=headers)
    assert r.status_code == 201, r.json
    assert r.json["source_app"] == "realestate" and r.json["source_ref"] == "closing:184"
