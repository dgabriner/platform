"""Today command center, blocked work, and weekly review."""
from datetime import date, timedelta

from platform_app.apps.projects.command import build_today
from platform_app.apps.projects.hierarchy import add_dependency, is_blocked
from platform_app.apps.projects.models.note import Note
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.apps.projects.models.task_dep import TaskDep
from platform_app.apps.projects.weekly import weekly_review
from platform_app.core.testing import make_row


def test_today_ranks_overdue_ahead_of_later_work(app, db):
    today = date(2026, 12, 23)
    project = make_row(Project, name="Rank (fake)", status="active")
    later = make_row(Task, project_id=project.id, title="Later (fake)", status="todo",
                     due_date=today + timedelta(days=10), priority="normal")
    overdue = make_row(Task, project_id=project.id, title="Late (fake)", status="todo",
                       due_date=today - timedelta(days=2), priority="high")
    with app.test_request_context("/"):
        snap = build_today(today=today)
    titles = [card["task"].title for card in snap["do_next"]]
    assert titles[0] == "Late (fake)"
    assert "Later (fake)" in titles
    assert overdue.id and later.id


def test_dependency_blocks_follow_on_task(app, db):
    project = make_row(Project, name="Deps (fake)", status="active")
    first = make_row(Task, project_id=project.id, title="First (fake)", status="todo")
    second = make_row(Task, project_id=project.id, title="Second (fake)", status="todo")
    add_dependency(second, first)
    db.session.commit()
    tasks = {first.id: first, second.id: second}
    rows = db.session.execute(db.select(TaskDep)).scalars().all()
    assert is_blocked(second, tasks, rows)
    assert not is_blocked(first, tasks, rows)
    with app.test_request_context("/"):
        snap = build_today(today=date.today())
    blocked_titles = [card["task"].title for card in snap["blocked"]]
    assert "Second (fake)" in blocked_titles
    do_next = [card["task"].title for card in snap["do_next"]]
    assert "Second (fake)" not in do_next


def test_overdue_group_includes_blocked_overdue_tasks(app, db):
    today = date.today()
    project = make_row(Project, name="Late block (fake)", status="active")
    first = make_row(Task, project_id=project.id, title="Gate (fake)", status="todo")
    late = make_row(Task, project_id=project.id, title="Late blocked (fake)", status="todo",
                    due_date=today - timedelta(days=1))
    add_dependency(late, first)
    db.session.commit()
    with app.test_request_context("/"):
        snap = build_today(today=today)
    assert any(t.title == "Late blocked (fake)" for t in snap["overdue"])
    assert all(card["task"].title != "Late blocked (fake)" for card in snap["do_next"])


def test_pending_decision_shows_on_today_page(client, login, viewer, app, db):
    project = make_row(Project, name="Decide (fake)", status="active")
    make_row(Note, project_id=project.id, title="Approve the pump (fake)", kind="decision",
             status="pending")
    login(viewer)
    html = client.get("/projects/").data.decode()
    assert 'data-today-command' in html
    assert "Approve the pump (fake)" in html
    assert 'data-today-group="decisions"' in html
    assert 'data-progress-tracking' in html


def test_weekly_review_lists_risks(app, db):
    today = date.today()
    project = make_row(Project, name="Week (fake)", status="active")
    make_row(Task, project_id=project.id, title="Late week (fake)", status="todo",
             due_date=today - timedelta(days=1))
    with app.test_request_context("/"):
        review = weekly_review(today=today)
    assert any("overdue" in risk for risk in review["risks"])
    assert any(t.title == "Late week (fake)" for t in review["suggested"])
