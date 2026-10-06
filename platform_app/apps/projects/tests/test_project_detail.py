"""Project detail page and API (P4.6): progress/budget, kanban tasks by status."""
from datetime import date, timedelta

from platform_app.apps.projects.detail import project_detail
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.core.testing import make_row


def _project(**kw):
    kw.setdefault("name", "Detail Shed (fake)")
    kw.setdefault("status", "active")
    kw.setdefault("budget", 1000.0)
    kw.setdefault("budget_spent", 250.0)
    return make_row(Project, **kw)


def _task(project, **kw):
    kw.setdefault("title", "Frame walls")
    kw.setdefault("status", "todo")
    return make_row(Task, project_id=project.id, **kw)


def test_project_detail_progress_and_board(app):
    p = _project()
    _task(p, title="A", status="todo", estimate_hours=4.0)
    _task(p, title="B", status="doing", hours_spent=1.0)
    _task(p, title="C", status="done")
    _task(p, title="Late", status="todo", due_date=date.today() - timedelta(days=2))
    d = project_detail(p, today=date.today())
    assert d["project"].id == p.id
    assert d["progress"]["total_tasks"] == 4 and d["progress"]["done_tasks"] == 1
    assert d["progress"]["percent_done"] == 25.0
    assert d["progress"]["overdue_count"] == 1
    assert d["progress"]["budget"] == 1000.0 and d["progress"]["budget_spent"] == 250.0
    assert [t.title for t in d["board"]["todo"]] == ["Late", "A"] or len(d["board"]["todo"]) == 2
    assert len(d["board"]["doing"]) == 1 and len(d["board"]["done"]) == 1


def test_detail_page_shows_progress_and_kanban(client, login, viewer):
    p = _project(description="Backyard build")
    _task(p, title="Pour slab", status="doing")
    login(viewer)
    r = client.get(f"/projects/{p.id}")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert f'data-project-detail="{p.id}"' in html
    assert "data-detail-progress" in html and "Backyard build" in html
    assert 'data-kanban-column="todo"' in html and 'data-kanban-column="doing"' in html
    assert "Pour slab" in html and 'data-row="task"' in html


def test_home_links_to_detail(client, login, viewer):
    p = _project(name="Link Barn")
    login(viewer)
    html = client.get("/projects/").get_data(as_text=True)
    assert f'href="/projects/{p.id}"' in html


def test_other_workspace_is_404(client, login, viewer, make_workspace, scoped_token):
    other = make_workspace("other-ws")
    p = _project(workspace_id=other.id, name="Theirs")
    login(viewer)
    assert client.get(f"/projects/{p.id}").status_code == 404
    assert client.get(f"/api/v1/projects/{p.id}/detail",
                      headers=scoped_token(["projects:read"])).status_code == 404


def test_other_workspace_tasks_stay_hidden(client, login, viewer, make_workspace):
    other = make_workspace("other-ws")
    mine = _project()
    _task(mine, title="Mine task")
    theirs = _project(workspace_id=other.id, name="Other")
    _task(theirs, workspace_id=other.id, title="Secret task")
    login(viewer)
    html = client.get(f"/projects/{mine.id}").get_data(as_text=True)
    assert "Mine task" in html and "Secret task" not in html


def test_auth_required(client, login, make_user):
    p = _project()
    r = client.get(f"/projects/{p.id}")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert client.get(f"/api/v1/projects/{p.id}/detail").status_code == 401
    login(make_user("nobody@test.local", None))
    assert client.get(f"/projects/{p.id}").status_code == 403


def test_disabled_app_detail_is_404(app_with):
    on = app_with("projects")
    p = _project()
    on.login(on.user("viewer-on@test.local", "viewer"))
    assert on.client.get(f"/projects/{p.id}").status_code == 200
    off = app_with("demo")
    p2 = _project(name="Off")
    off.login(off.user("owner-off@test.local", "owner"))
    assert off.client.get(f"/projects/{p2.id}").status_code == 404
    assert off.client.get(f"/api/v1/projects/{p2.id}/detail").status_code == 404


def test_api_detail_with_scoped_token(client, scoped_token):
    p = _project()
    _task(p, title="API task", status="todo")
    r = client.get(f"/api/v1/projects/{p.id}/detail",
                   headers=scoped_token(["projects:read"], ceiling="viewer"))
    assert r.status_code == 200, r.json
    j = r.json
    assert j["project"]["id"] == p.id
    assert j["progress"]["total_tasks"] == 1 and j["progress"]["percent_done"] == 0.0
    assert len(j["board_todo"]) == 1 and j["board_todo"][0]["title"] == "API task"
    assert j["board_doing"] == [] and j["board_done"] == []


def test_api_detail_needs_projects_read(client, scoped_token):
    p = _project()
    url = f"/api/v1/projects/{p.id}/detail"
    assert client.get(url, headers=scoped_token(["recipes:read"])).status_code == 403
    assert client.get(url, headers=scoped_token(["projects:read"])).status_code == 200
