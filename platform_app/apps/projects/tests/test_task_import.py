"""Task CSV import and quick add. No live services."""
from datetime import date, timedelta
from io import BytesIO

from platform_app.apps.projects.import_tasks import (
    MAX_UPLOAD_BYTES, ImportLimitError, import_tasks_csv, parse_tasks_csv,
)
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task

CSV = (
    "title,area,project,due_date,priority,status\n"
    "File sales tax,SF/LV,La Victoria Bookkeeping,2026-10-20,high,todo\n"
    "Order flour,SF/LV,Sour Flour Operations,2026-10-11,normal,doing\n"
)


def test_parse_requires_title_and_checks_choices():
    rows, errors = parse_tasks_csv(CSV)
    assert len(rows) == 2 and not [e for e in errors if e.startswith("line")]
    assert rows[0]["project"] == "La Victoria Bookkeeping" and rows[0]["priority"] == "high"
    bad, errs = parse_tasks_csv("title,priority\nPay bills,urgent\n")
    assert bad == [] and any("priority" in e for e in errs)
    missing, errs = parse_tasks_csv("area,project\nPersonal,Inbox\n")
    assert missing == [] and any("title" in e for e in errs)


def test_import_creates_projects_and_reimport_updates(app, db):
    with app.test_request_context("/"):
        first = import_tasks_csv(CSV)
        assert first["added"] == 2 and first["updated"] == 0
        again = import_tasks_csv(
            "title,area,project,due_date,priority,status\n"
            "File sales tax,SF/LV,La Victoria Bookkeeping,2026-11-01,low,done\n"
        )
        assert again["added"] == 0 and again["updated"] == 1
    task = db.session.execute(db.select(Task).where(Task.title == "File sales tax")).scalar_one()
    assert task.status == "done" and task.priority == "low" and task.due_date == date(2026, 11, 1)
    projects = db.session.execute(db.select(Project)).scalars().all()
    assert {p.name for p in projects} == {"La Victoria Bookkeeping", "Sour Flour Operations"}
    assert all(p.area == "SF/LV" for p in projects)
    assert db.session.execute(db.select(db.func.count()).select_from(Task)).scalar() == 2


def test_import_does_not_touch_another_workspace(app, db, make_workspace):
    other = make_workspace("other-ws")
    other_project = Project(workspace_id=other.id, name="La Victoria Bookkeeping", area="Personal")
    db.session.add(other_project)
    db.session.commit()
    with app.test_request_context("/"):
        import_tasks_csv(CSV)
    db.session.refresh(other_project)
    assert other_project.area == "Personal"
    assert db.session.execute(
        db.select(Task).where(Task.workspace_id == other.id)
    ).scalar() is None


def test_blank_project_uses_inbox(app, db):
    with app.test_request_context("/"):
        result = import_tasks_csv("title,area\nCall the mill,Personal\n")
    assert result["added"] == 1
    project = db.session.execute(db.select(Project)).scalar_one()
    assert project.name == "Inbox" and project.area == "Personal"


def test_upload_cap():
    try:
        from platform_app.apps.projects.import_tasks import decode_upload
        decode_upload(b"x" * (MAX_UPLOAD_BYTES + 1))
    except ImportLimitError as exc:
        assert "too large" in str(exc)
    else:
        raise AssertionError("expected ImportLimitError")


def test_member_quick_add_and_inbox_page(client, login, member, viewer):
    login(member)
    r = client.post("/projects/quick", data={
        "title": "Committee notes",
        "area": "SF State",
        "project": "Student Affairs Committee",
        "due_date": (date.today() - timedelta(days=1)).isoformat(),
        "priority": "high",
        "status": "todo",
    }, follow_redirects=True)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Added Committee notes" in html
    assert 'data-area="SF State"' in html
    inbox = client.get("/projects/?focus=overdue")
    body = inbox.get_data(as_text=True)
    assert 'data-inbox="overdue"' in body and "Committee notes" in body
    client.post("/logout")
    login(viewer)
    denied = client.post("/projects/quick", data={"title": "Nope"})
    assert denied.status_code == 403


def test_member_imports_csv_page(client, login, member, viewer):
    login(viewer)
    assert client.post(
        "/projects/tasks/import",
        data={"file": (BytesIO(CSV.encode()), "tasks.csv")},
        content_type="multipart/form-data",
    ).status_code == 403
    client.post("/logout")
    login(member)
    home = client.get("/projects/")
    assert 'data-import-form="tasks"' in home.get_data(as_text=True)
    r = client.post(
        "/projects/tasks/import",
        data={"file": (BytesIO(b"x" * (MAX_UPLOAD_BYTES + 1)), "big.csv")},
        content_type="multipart/form-data",
    )
    assert r.status_code == 400
    ok = client.post(
        "/projects/tasks/import",
        data={"file": (BytesIO(CSV.encode()), "tasks.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert ok.status_code == 200 and "Import complete" in ok.get_data(as_text=True)
    assert "La Victoria Bookkeeping" in ok.get_data(as_text=True)


def test_parse_oversized_cell_is_a_file_error_not_a_crash():
    rows, errors = parse_tasks_csv("title,area\n" + "x" * (200 * 1024) + ",Personal\n")
    assert rows == [] and errors and errors[0].startswith("CSV could not be read")
