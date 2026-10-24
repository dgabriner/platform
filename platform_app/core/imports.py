"""One CSV import path for every app.

An app declares fields (name, required, parser) and an ``apply`` that upserts inside the
current workspace. The helper owns header names, size and row caps, per-line errors, the
template download, and dry-run. Numbers go through ``parse_import_number`` (``parse_finite``
after a leading ``$`` and thousands commas are stripped).

Register from ``platform_app/apps/<name>/csv_import.py``. The CLI loads those modules.
"""
import csv
import importlib
import io
import re

import click
from flask import Response, current_app, redirect, render_template, request, url_for
from flask.cli import with_appcontext

from platform_app.core import registry
from platform_app.core.extensions import db
from platform_app.core.models.workspace import Workspace
from platform_app.core.numbers import NotFiniteError, parse_finite
from platform_app.core.ui import flash_error, flash_ok
from platform_app.core.workspaces import _ENV_KEY, ensure_default_workspace

# Stdlib csv default. A bigger cell raises csv.Error, which we turn into a file error.
CELL_LIMIT = 128 * 1024

_IMPORTERS = {}


class ImportLimitError(ValueError):
    """Size or row cap. The message is safe to flash."""


class Field:
    """One declared column. ``required`` means the header must be present."""

    def __init__(self, name, *, required=False, parser=None):
        self.name = name
        self.required = required
        self.parser = parser


def norm_header(name) -> str:
    """Lowercase, then any run of non-letters becomes one underscore."""
    return re.sub(r"[^a-z0-9]+", "_", (name or "").strip().lower()).strip("_")


def _clean_number(value, field):
    label = field or "value"
    if value is None or isinstance(value, bool):
        kind = "is required" if value is None else "must be a number"
        raise NotFiniteError(f"{label} {kind}", field=label, value=value)
    text = str(value).strip()
    if text.startswith("$"):
        text = text[1:].strip()
    elif text.startswith("-$") or text.startswith("$-"):
        text = "-" + text[2:].strip()
    if "," in text:
        text = text.replace(",", "")
    return text


def parse_import_number(value, *, min=None, max=None, allow_negative=True, field=None) -> float:
    """Finite float. Accepts ``1,234.50`` and ``$12``. Refuses nan, inf, and overflow."""
    return parse_finite(_clean_number(value, field), min=min, max=max,
                        allow_negative=allow_negative, field=field)


def parse_import_whole(value, *, min=None, max=None, allow_negative=False, field=None) -> int:
    """Whole number via ``parse_import_number``. A fraction is a line error, not a write."""
    number = parse_import_number(value, min=min, max=max, allow_negative=allow_negative, field=field)
    if not number.is_integer():
        label = field or "value"
        raise NotFiniteError(f"{label} must be a whole number", field=label, value=value)
    return int(number)


class CsvImporter:
    """Subclass, set ``app`` and ``fields``, implement ``apply``, and register."""

    app = ""
    label = ""
    fields = ()
    columns = ()  # template order; empty means field order
    max_bytes = 256 * 1024
    max_rows = 500
    note_unknown = True

    def column_names(self):
        return tuple(self.columns) if self.columns else tuple(f.name for f in self.fields)

    def template_csv(self) -> str:
        buf = io.StringIO()
        csv.writer(buf, lineterminator="\n").writerow(self.column_names())
        return buf.getvalue()

    def decode(self, raw: bytes) -> str:
        if len(raw) > self.max_bytes:
            raise ImportLimitError(
                f"CSV too large (max {self.max_bytes // 1024} KiB; got {len(raw)} bytes)")
        return raw.decode("utf-8")

    def parse(self, text: str):
        """Return ``(rows, errors, skipped)``. Raises ImportLimitError over the row cap.

        A csv error (including a cell over 128 KiB) is a file error, not an exception.
        """
        if text.startswith("\ufeff"):
            text = text.lstrip("\ufeff")
        reader = csv.DictReader(io.StringIO(text))
        previous = csv.field_size_limit()
        csv.field_size_limit(CELL_LIMIT)
        try:
            try:
                if not reader.fieldnames:
                    return [], ["CSV has no header row"], []
                raw_rows = list(reader)
            except csv.Error as exc:
                return [], [f"CSV could not be read: {exc}"], []
        finally:
            csv.field_size_limit(previous)
        headers = [norm_header(h) for h in reader.fieldnames if h and str(h).strip()]
        allowed = {f.name for f in self.fields}
        missing = [f.name for f in self.fields if f.required and f.name not in headers]
        if missing:
            return [], [f"missing required column(s): {', '.join(missing)}"], []
        unknown = [h for h in headers if h not in allowed]
        if len(raw_rows) > self.max_rows:
            raise ImportLimitError(f"too many rows (max {self.max_rows}; got {len(raw_rows)})")
        rows, errors, skipped = [], [], []
        for i, raw in enumerate(raw_rows, start=2):
            cells = {norm_header(k): v for k, v in raw.items() if k}
            try:
                row = self._row(cells)
            except ValueError as exc:
                msg = f"line {i}: {exc}"
                errors.append(msg)
                skipped.append({"line": i, "error": msg})
                continue
            row["line"] = i
            rows.append(row)
        if unknown and self.note_unknown:
            errors.append(f"ignored unknown column(s): {', '.join(sorted(set(unknown)))}")
        return rows, errors, skipped

    def _row(self, cells):
        out = {}
        for field in self.fields:
            raw = cells.get(field.name)
            text = "" if raw is None else str(raw).strip()
            out[field.name] = field.parser(text) if field.parser else text
        return out

    def apply(self, rows):
        """Upsert ``rows`` in the current workspace. Do not commit."""
        raise NotImplementedError

    def run(self, text, *, commit=True, dry_run=False):
        """Parse and upsert. Dry-run rolls back and still returns created, updated, skipped."""
        rows, errors, skipped = self.parse(text)
        nested = db.session.begin_nested() if dry_run else None
        try:
            outcome = self.apply(rows)
            if nested is not None:
                nested.rollback()
            elif commit:
                db.session.commit()
        except Exception:
            if nested is not None:
                nested.rollback()
            raise
        if dry_run:
            db.session.expire_all()
        return {
            "added": outcome.get("added", 0),
            "updated": outcome.get("updated", 0),
            "created": outcome.get("created", []),
            "updated_rows": outcome.get("updated_rows", []),
            "errors": errors,
            "skipped": len(skipped),
            "skipped_rows": skipped,
            "dry_run": dry_run,
        }


def register_importer(importer):
    _IMPORTERS[importer.app] = importer


def load_importers():
    """Import each enabled app's ``csv_import`` module so it can register.

    Called on every lookup. Importing an already loaded module is cheap, and a later
    app config that enables a different set still picks up that set.
    """
    enabled = set(registry.enabled_names())
    for name in enabled:
        module = f"platform_app.apps.{name}.csv_import"
        try:
            importlib.import_module(module)
        except ModuleNotFoundError as exc:
            if exc.name != module:
                raise


def get_importer(app_name):
    load_importers()
    if app_name not in set(registry.enabled_names()):
        return None
    return _IMPORTERS.get(app_name)


def template_response(importer):
    filename = f"{importer.app}-{importer.label or 'import'}-template.csv"
    return Response(
        importer.template_csv(), mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def receive_upload(importer, *, redirect_endpoint):
    """POST handler: write, or render the preview when ``dry_run=1``. Member routes call this."""
    f = request.files.get("file")
    if f is None or not f.filename:
        flash_error("Choose a CSV file to import")
        return redirect(url_for(redirect_endpoint))
    dry = request.form.get("dry_run") == "1"
    try:
        result = importer.run(importer.decode(f.read(importer.max_bytes + 1)), dry_run=dry)
    except ImportLimitError as exc:
        flash_error(str(exc))
        return redirect(url_for(redirect_endpoint)), 400
    except UnicodeDecodeError:
        flash_error("CSV must be UTF-8")
        return redirect(url_for(redirect_endpoint))
    if dry:
        return render_template("imports/preview.html", result=result, importer=importer,
                               home=url_for(redirect_endpoint))
    parts = []
    if result["added"]:
        parts.append(f"{result['added']} added")
    if result["updated"]:
        parts.append(f"{result['updated']} updated")
    if parts:
        flash_ok("Import complete: " + ", ".join(parts) + ".")
    if result["errors"]:
        flash_error("; ".join(result["errors"][:5]))
    return redirect(url_for(redirect_endpoint))


def _pin_workspace(workspace_id):
    """Request context whose current workspace is ``workspace_id`` (or the default).

    ``current_workspace_id`` only resolves inside a request. The CLI is not a signed-in
    request, so this pins the id on the request cache. It does not change login or headers.
    """
    if workspace_id is None:
        ws = ensure_default_workspace()
    else:
        ws = db.session.get(Workspace, workspace_id)
        if ws is None:
            raise click.ClickException(f"No workspace {workspace_id}")
    ctx = current_app.test_request_context("/")
    ctx.push()
    request.environ[_ENV_KEY] = (ws.id, None)
    return ctx


@click.command("import")
@click.argument("app_name")
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
@click.option("--dry-run", is_flag=True, help="Report what would change and do not write.")
@click.option("--workspace", "workspace_id", type=int, default=None,
              help="Workspace id. Default: the default workspace.")
@with_appcontext
def import_cmd(app_name, path, dry_run, workspace_id):
    """Import a CSV for an app: flask import <app> <file>."""
    importer = get_importer(app_name)
    if importer is None:
        raise click.ClickException(f"No CSV importer for {app_name!r}")
    with open(path, "rb") as fh:
        raw = fh.read(importer.max_bytes + 1)
    ctx = _pin_workspace(workspace_id)
    try:
        try:
            result = importer.run(importer.decode(raw), dry_run=dry_run)
        except ImportLimitError as exc:
            raise click.ClickException(str(exc)) from None
        except UnicodeDecodeError:
            raise click.ClickException("CSV must be UTF-8") from None
    finally:
        ctx.pop()
    verb = "dry run" if dry_run else "imported"
    click.echo(
        f"{importer.app} {verb}: created {result['added']}, "
        f"updated {result['updated']}, skipped {result['skipped']}")
    for err in result["errors"]:
        click.echo(err)
