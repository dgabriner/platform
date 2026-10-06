"""Projects progress and budget tracking (fake sample data, no network)."""
from datetime import date, timedelta

from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.apps.projects.progress import project_progress, projects_by_urgency
from platform_app.core.extensions import db
from platform_app.core.testing import make_row


def test_project_progress_metrics(app, db):
    today = date(2026, 10, 5)
    p = make_row(Project, name="Build (fake)", budget=1000, budget_spent=250,
                 target_date=today + timedelta(days=7))
    tasks = [
        make_row(Task, project_id=p.id, title="Done (fake)", status="done",
                 estimate_hours=4, hours_spent=5, due_date=today - timedelta(days=1)),
        make_row(Task, project_id=p.id, title="Overdue (fake)", status="todo",
                 estimate_hours=2, hours_spent=0, due_date=today - timedelta(days=2)),
        make_row(Task, project_id=p.id, title="Later (fake)", status="todo",
                 estimate_hours=6, hours_spent=1, due_date=today + timedelta(days=3)),
    ]
    row = project_progress(p, tasks, today=today)
    assert row["percent_done"] == round(100 / 3, 1) or abs(row["percent_done"] - 33.3) < 0.2
    assert row["hours_planned"] == 12 and row["hours_used"] == 6
    assert row["overdue_count"] == 1 and row["overdue"][0].title == "Overdue (fake)"


def test_urgency_sorts_overdue_first(app, db):
    today = date(2026, 10, 5)
    calm = make_row(Project, name="Calm (fake)", target_date=today + timedelta(days=30))
    urgent = make_row(Project, name="Urgent (fake)", target_date=today + timedelta(days=5))
    make_row(Task, project_id=urgent.id, title="Late (fake)", status="todo",
             due_date=today - timedelta(days=1))
    make_row(Task, project_id=calm.id, title="Ok (fake)", status="todo",
             due_date=today + timedelta(days=10))
    tasks_by = {}
    for t in db.session.execute(db.select(Task)).scalars():
        tasks_by.setdefault(t.project_id, []).append(t)
    rows = projects_by_urgency([calm, urgent], tasks_by, today=today)
    assert rows[0]["project"].name == "Urgent (fake)"


def test_home_shows_progress_section(client, login, viewer, app, db):
    from platform_app.apps.projects import seed
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/projects/").data.decode()
    assert 'data-progress-tracking' in html and "Progress and budget" in html
    assert 'data-row="project-progress"' in html
