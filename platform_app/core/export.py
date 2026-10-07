"""CSV export shared by every app (P3.3).

An app lists a fixed set of columns for its main table and calls export_csv() from both its page
route and its API route:

    COLUMNS = ("id", "name", "category", "created_at")
    return export_csv(Commodity, COLUMNS, app="commodities", table="commodities")

Rows come from model.scoped(), so only the current workspace is exported. The response streams
one row at a time with the stdlib csv module and is named <app>-<table>-<YYYY-MM-DD>.csv (the
date is today in DISPLAY_TZ). The header row is always sent, even for an empty table.

Formula injection: a text cell gets a leading single quote, so a spreadsheet shows it as text
instead of running it, when it starts with a tab or carriage return, or when its first character
after any leading whitespace (spaces, tabs, CR, LF and other Unicode whitespace) is =, +, -, @
or | (P3.6). The original text is kept after the quote. Numbers, booleans and dates are written
by this module (never user text), so a negative number stays a number.
"""
import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal

from flask import Response, current_app, stream_with_context

from platform_app.core.extensions import db
from platform_app.core.utils import to_local, utcnow

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")   # risky as the very first character
FORMULA_CHARS = ("=", "+", "-", "@", "|")              # risky after leading whitespace (P3.6)
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
# Never export these, whatever an app lists: workspace ids are internal, the rest are secrets.
FORBIDDEN_WORDS = ("workspace_id", "hash", "token", "password", "secret")


def escape_cell(value) -> str:
    """One CSV cell as text, with formula-looking text cells prefixed by a single quote."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.isoformat() + ("Z" if value.tzinfo is None else "")  # stored as naive UTC
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float, Decimal)):
        return str(value)
    text = str(value)
    return "'" + text if is_formula_like(text) else text


def is_formula_like(text: str) -> bool:
    """True when a spreadsheet could read `text` as a formula or command (see module docstring)."""
    return text.startswith(FORMULA_PREFIXES) or text.lstrip().startswith(FORMULA_CHARS)


def check_columns(model, columns) -> tuple:
    """The column list as a tuple; raises ValueError for unknown, internal or secret columns."""
    columns = tuple(columns)
    if not columns:
        raise ValueError(f"{model.__name__}: export needs at least one column")
    for c in columns:
        if any(w in c.lower() for w in FORBIDDEN_WORDS):
            raise ValueError(f"{model.__name__}: column {c!r} must not be exported")
        if not hasattr(model, c):
            raise ValueError(f"{model.__name__} has no column {c!r}")
    return columns


def csv_filename(app: str, table: str, today: date | None = None) -> str:
    for part in (app, table):
        if not NAME_RE.match(part):
            raise ValueError(f"Bad export name part {part!r}: use lower case letters, digits, - and _")
    if today is None:
        today = to_local(utcnow(), current_app.config.get("DISPLAY_TZ", "America/Los_Angeles")).date()
    return f"{app}-{table}-{today.isoformat()}.csv"


def stream_rows(columns, rows):
    """Yield CSV text: the header row, then one line per row (attributes named by columns)."""
    buf = io.StringIO()
    writer = csv.writer(buf)

    def flush():
        out = buf.getvalue()
        buf.seek(0)
        buf.truncate(0)
        return out

    writer.writerow([escape_cell(c) for c in columns])
    yield flush()
    for row in rows:
        writer.writerow([escape_cell(getattr(row, c)) for c in columns])
        yield flush()


def csv_response(columns, rows, *, app: str, table: str) -> Response:
    resp = Response(stream_with_context(stream_rows(columns, rows)), mimetype="text/csv")
    resp.headers["Content-Disposition"] = f'attachment; filename="{csv_filename(app, table)}"'
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


def export_csv(model, columns, *, app: str, table: str, order_by=None) -> Response:
    """Stream every row of `model` in the current workspace as CSV (oldest first by default).

    Call it from a view that already checked the role (@requires_role("viewer")). The query is
    built here, inside the request, so it is pinned to this request's workspace."""
    columns = check_columns(model, columns)
    stmt = model.scoped().order_by(model.id if order_by is None else order_by)

    def rows():
        yield from db.session.execute(stmt.execution_options(yield_per=500)).scalars()
    return csv_response(columns, rows(), app=app, table=table)
