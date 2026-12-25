"""CSV import of opportunities. No network: source URLs are stored and never fetched.

Caps: MAX_UPLOAD_BYTES (256 KiB) and MAX_IMPORT_ROWS (500). A file over either cap is refused
as a whole. A bad cell is a per-line error; the other rows still import.

Re-import matches a row in this workspace by name (case-insensitive) and updates it. An empty
cell does not wipe a stored value. Two existing rows with the same name: that line is an error.
Within one file, a later row with the same name updates the earlier one.

Text a spreadsheet would read as a formula is stored with a leading single quote.
"""
import csv
import io
import re
from datetime import datetime

from platform_app.apps.opportunities.models.opportunity import Opportunity
from platform_app.apps.opportunities.rules import KINDS, check_amounts, check_source_url
from platform_app.core.export import is_formula_like
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

MAX_UPLOAD_BYTES = 256 * 1024
MAX_IMPORT_ROWS = 500

HEADERS = {
    "name": ("name", "title", "opportunity"),
    "kind": ("type", "kind"),
    "source_url": ("source_url", "source url", "url", "link", "source"),
    "amount_min": ("amount_min", "amount min", "min", "min amount", "minimum"),
    "amount_max": ("amount_max", "amount max", "max", "max amount", "maximum"),
    "deadline": ("deadline", "due", "due date"),
    "status": ("status",),
    "notes": ("notes", "note", "comments"),
    "owner_area": ("owner_area", "owner area", "area", "owner"),
}
KIND_ALIASES = {kind: kind for kind in KINDS}
KIND_ALIASES.update({
    "agricultural grant": "ag_grant",
    "ag grant": "ag_grant",
    "government grant": "grant",
    "consulting engagement": "consulting",
    "employment opportunity": "employment",
    "used industrial equipment": "equipment",
})
STATUS_ALIASES = {
    "new": "new",
    "researching": "researching",
    "research": "researching",
    "applying": "applying",
    "apply": "applying",
    "passed": "passed",
    "pass": "passed",
    "won": "won",
    "discovered": "discovered",
    "screening": "screening",
    "qualified": "qualified",
    "preparing": "preparing",
    "submitted": "submitted",
    "awaiting decision": "awaiting_decision",
    "awarded": "awarded",
    "declined": "declined",
    "closed": "closed",
}
OWNER_AREA_ALIASES = {
    "sf lv": "sf_lv",
    "sf/lv": "sf_lv",
    "sf state": "sf_state",
    "farm": "farm",
    "personal": "personal",
}


class ImportLimitError(ValueError):
    """Size or row cap exceeded. The message is safe to show (HTTP 400)."""


def decode_upload(raw: bytes) -> str:
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ImportLimitError(f"CSV too large (max {MAX_UPLOAD_BYTES // 1024} KiB; got {len(raw)} bytes)")
    return raw.decode("utf-8")


def _norm_header(header: str) -> str:
    text = re.sub(r"[^a-z0-9]+", " ", (header or "").lower())
    return " ".join(text.split())


_ALIAS = {_norm_header(alias): field for field, aliases in HEADERS.items() for alias in aliases}


def _norm_value(value: str) -> str:
    return " ".join(re.sub(r"[_\-]+", " ", value.strip().lower()).split())


def _text(value: str, limit: int) -> str:
    value = value[:limit]
    return "'" + value[: limit - 1] if is_formula_like(value) else value


def _choice(value: str, aliases: dict, label: str):
    key = _norm_value(value)
    found = aliases.get(key)
    if found is None and "/" in key:
        found = aliases.get(" ".join(key.replace("/", " ").split()))
    if found is None:
        raise ValueError(f"unknown {label} {value[:40]!r}")
    return found


def _date(value: str):
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    raise ValueError(f"deadline must be YYYY-MM-DD or M/D/YYYY (got {value[:20]!r})")


def parse_row(cells: dict) -> dict:
    """Field dict for one row (only non-empty cells). ValueError names the bad cell."""
    name = (cells.get("name") or "").strip()
    if not name:
        raise ValueError("name is required")
    out = {"name": _text(name, 200)}
    if cells.get("kind"):
        out["kind"] = _choice(cells["kind"], KIND_ALIASES, "type")
    if cells.get("status"):
        out["status"] = _choice(cells["status"], STATUS_ALIASES, "status")
    if cells.get("owner_area"):
        out["owner_area"] = _choice(cells["owner_area"], OWNER_AREA_ALIASES, "owner area")
    if cells.get("source_url"):
        out["source_url"] = check_source_url(cells["source_url"])
    if cells.get("notes"):
        out["notes"] = _text(cells["notes"], 5000)
    if cells.get("deadline"):
        out["deadline"] = _date(cells["deadline"])
    amount_min = cells.get("amount_min") or ""
    amount_max = cells.get("amount_max") or ""
    if amount_min or amount_max:
        parsed_min, parsed_max = check_amounts(amount_min or None, amount_max or None)
        if amount_min:
            out["amount_min"] = parsed_min
        if amount_max:
            out["amount_max"] = parsed_max
    return out


def parse_opportunities_csv(text: str):
    """([(line, fields)], errors). Raises ImportLimitError. Does not touch the database."""
    text = text.lstrip("\ufeff")
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        raise ImportLimitError("CSV is empty") from None
    fields = [_ALIAS.get(_norm_header(cell)) for cell in header]
    if "name" not in fields:
        raise ImportLimitError("CSV needs a name column")
    rows = []
    errors = []
    count = 0
    for line_no, raw in enumerate(reader, start=2):
        if not any(cell.strip() for cell in raw):
            continue
        count += 1
        if count > MAX_IMPORT_ROWS:
            raise ImportLimitError(f"CSV has more than {MAX_IMPORT_ROWS} rows")
        cells = {}
        for idx, value in enumerate(raw):
            if idx >= len(fields) or not fields[idx]:
                continue
            text_value = value.strip()
            if text_value:
                cells[fields[idx]] = text_value
        try:
            rows.append((line_no, parse_row(cells)))
        except ValueError as exc:
            errors.append(f"line {line_no}: {exc}")
    return rows, errors


def import_opportunities_csv(text: str, *, commit: bool = True) -> dict:
    """Import into the current workspace. Returns added, updated, and per-line errors."""
    parsed, errors = parse_opportunities_csv(text)
    workspace_id = current_workspace_id()
    existing = db.session.execute(Opportunity.scoped()).scalars().all()
    by_name = {}
    for obj in existing:
        by_name.setdefault(obj.name.strip().lower(), []).append(obj)
    added = updated = 0
    for line_no, fields in parsed:
        key = fields["name"].strip().lower()
        hits = by_name.get(key, [])
        if len(hits) > 1:
            errors.append(f"line {line_no}: {fields['name']!r} matches {len(hits)} rows; merge them first")
            continue
        if hits:
            obj = hits[0]
            merged_min = fields["amount_min"] if "amount_min" in fields else obj.amount_min
            merged_max = fields["amount_max"] if "amount_max" in fields else obj.amount_max
            try:
                check_amounts(merged_min, merged_max)
            except ValueError as exc:
                errors.append(f"line {line_no}: {exc}")
                continue
            for column, value in fields.items():
                setattr(obj, column, value)
            updated += 1
        else:
            obj = Opportunity(
                workspace_id=workspace_id,
                name=fields["name"],
                kind=fields.get("kind", "grant"),
                status=fields.get("status", "new"),
                owner_area=fields.get("owner_area", "sf_lv"),
                source_url=fields.get("source_url"),
                amount_min=fields.get("amount_min"),
                amount_max=fields.get("amount_max"),
                deadline=fields.get("deadline"),
                notes=fields.get("notes"),
            )
            db.session.add(obj)
            by_name[key] = [obj]
            added += 1
    if commit:
        db.session.commit()
    return {"added": added, "updated": updated, "errors": errors}
