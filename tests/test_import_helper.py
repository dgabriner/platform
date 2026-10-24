"""Core CSV import helper: caps, dry-run, CLI, lenient numbers, task behavior."""
from datetime import date
from io import BytesIO

import pytest

from platform_app.apps.projects.import_tasks import (
    MAX_IMPORT_ROWS, MAX_UPLOAD_BYTES, import_tasks_csv, parse_tasks_csv,
)
from platform_app.apps.projects.models.task import Task
from platform_app.core.imports import Field, ImportLimitError, CsvImporter, parse_import_number, parse_import_whole
from platform_app.core.numbers import NotFiniteError
from platform_app.core.testing import BAD_NUMBERS


class _AmountImporter(CsvImporter):
    app = "amount"
    label = "amount"
    fields = (Field("amount", required=True, parser=lambda raw: parse_import_number(raw, field="amount")),)

    def apply(self, rows):
        return {"added": len(rows), "updated": 0, "created": [], "updated_rows": []}


def test_lenient_number_field_accepts_commas_and_dollar():
    assert parse_import_number("1,234.50", field="amount") == 1234.5
    assert parse_import_number("$12", field="amount") == 12.0
    assert parse_import_number("$1,234.50", field="amount") == 1234.5
    rows, errors, skipped = _AmountImporter().parse('amount\n"1,234.50"\n$12\n"$1,234.50"\n')
    assert errors == [] and skipped == []
    assert [row["amount"] for row in rows] == [1234.5, 12.0, 1234.5]


@pytest.mark.parametrize("bad", BAD_NUMBERS)
def test_parse_import_number_refuses_bad_numbers(bad):
    with pytest.raises(NotFiniteError):
        parse_import_number(bad, field="amount")


def test_parse_import_whole_refuses_negative_and_fraction():
    with pytest.raises(NotFiniteError):
        parse_import_whole("-1", field="servings", allow_negative=False, min=0)
    with pytest.raises(NotFiniteError):
        parse_import_whole("1,234.50", field="servings", allow_negative=False, min=0)
    assert parse_import_whole("$12", field="servings", allow_negative=False, min=0) == 12
    assert parse_import_whole("1,234", field="minutes", allow_negative=False, min=0) == 1234


def test_task_headers_normalize_and_unknown_columns_are_ignored():
    rows, errors = parse_tasks_csv("Title,Due Date,Notes\nPay bills,2026-10-20,later\n")
    assert len(rows) == 1 and not [e for e in errors if e.startswith("line")]
    assert rows[0]["due_date"] == date(2026, 10, 20)
    assert rows[0]["project"] == "Inbox" and rows[0]["priority"] == "normal"
    assert any(e.startswith("ignored unknown column") and "notes" in e for e in errors)


def test_task_dry_run_counts_without_writing(app, db):
    text = "title,priority\nPay bills,low\nPay bills,high\n"
    with app.test_request_context("/"):
        preview = import_tasks_csv(text, dry_run=True)
    assert preview["added"] == 1 and preview["updated"] == 1 and preview["dry_run"] is True
    assert preview["created"][0]["title"] == "Pay bills"
    assert db.session.execute(db.select(db.func.count()).select_from(Task)).scalar() == 0
    with app.test_request_context("/"):
        done = import_tasks_csv(text)
    assert done["added"] == 1 and done["updated"] == 1
    task = db.session.execute(db.select(Task)).scalar_one()
    assert task.priority == "high" and task.title == "Pay bills"


def test_task_row_cap_and_huge_cell():
    text = "title\n" + "".join(f"t{i}\n" for i in range(MAX_IMPORT_ROWS + 1))
    with pytest.raises(ImportLimitError):
        parse_tasks_csv(text)
    rows, errors = parse_tasks_csv("title\n" + ("x" * (200 * 1024)) + "\n")
    assert rows == [] and errors and errors[0].startswith("CSV could not be read")


def test_task_preview_page_does_not_write(client, login, member, db):
    login(member)
    home = client.get("/projects/")
    assert 'data-import-form="tasks"' in home.get_data(as_text=True)
    assert "Preview" in home.get_data(as_text=True)
    body = b"title,priority\nCall the mill,high\n,urgent\n"
    preview = client.post(
        "/projects/tasks/import",
        data={"dry_run": "1", "file": (BytesIO(body), "tasks.csv")},
        content_type="multipart/form-data",
    )
    page = preview.get_data(as_text=True)
    assert preview.status_code == 200 and 'data-import-preview="projects"' in page
    assert "Call the mill" in page and "skipped" in page
    assert db.session.execute(db.select(db.func.count()).select_from(Task)).scalar() == 0
    template = client.get("/projects/tasks/import/template")
    assert template.status_code == 200
    assert template.data.decode() == "title,area,project,due_date,priority,status\n"
    assert template.mimetype == "text/csv"


def test_task_upload_bad_encoding_and_oversize_are_not_500(client, login, member):
    login(member)
    bad = client.post(
        "/projects/tasks/import",
        data={"file": (BytesIO(b"title\n\xff\n"), "bad.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert bad.status_code == 200 and "UTF-8" in bad.get_data(as_text=True)
    huge = client.post(
        "/projects/tasks/import",
        data={"file": (BytesIO(b"x" * (MAX_UPLOAD_BYTES + 1)), "big.csv")},
        content_type="multipart/form-data",
    )
    assert huge.status_code == 400


def test_cli_import_dry_run_and_workspace(app, db, make_workspace, tmp_path):
    path = tmp_path / "tasks.csv"
    path.write_text("title,area\nCall the mill,Personal\n", encoding="utf-8")
    runner = app.test_cli_runner()
    dry = runner.invoke(args=["import", "projects", str(path), "--dry-run"])
    assert dry.exit_code == 0, dry.output
    assert "dry run" in dry.output and "created 1" in dry.output
    assert db.session.execute(db.select(db.func.count()).select_from(Task)).scalar() == 0
    other = make_workspace("import-ws")
    wrote = runner.invoke(args=["import", "projects", str(path), "--workspace", str(other.id)])
    assert wrote.exit_code == 0, wrote.output
    assert "imported" in wrote.output
    task = db.session.execute(db.select(Task)).scalar_one()
    assert task.workspace_id == other.id and task.title == "Call the mill"
    missing = runner.invoke(args=["import", "projects", str(path), "--workspace", "999999"])
    assert missing.exit_code != 0
    unknown = runner.invoke(args=["import", "no-such-app", str(path)])
    assert unknown.exit_code != 0
    path.write_bytes(b"title\n\xff\n")
    bad = runner.invoke(args=["import", "projects", str(path), "--workspace", str(other.id)])
    assert bad.exit_code != 0
    assert "UTF-8" in (bad.output + (bad.stderr or ""))
