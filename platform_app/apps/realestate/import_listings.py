"""CSV import of saved listings.

Columns, after lowercasing headers and turning spaces into underscores:
name (required), price, acres or acreage, drive_minutes or drive_time or drive,
notes, status, and optional address, county, state.

Drive time is whole minutes ("240" or "240 min") or hours with optional minutes
("4 hours", "4h", "1.5 hrs", "4h 30m"), from 0 to 1440 minutes. Anything else, such as
"-30" or "4h30", is rejected for that line.
Status is watching, visited, passed, or new. A blank status on a new row is watching.
Re-import matches one property in the workspace by name, ignoring case, and updates
only the cells that are filled in. Two properties with the same name are left alone
and the row is reported. Price and status changes still go through the change log.
"""
import csv
import io
import re

from platform_app.apps.realestate import STATUSES
from platform_app.apps.realestate.changes import change_context
from platform_app.apps.realestate.models.property import Property
from platform_app.core.export import is_formula_like
from platform_app.core.extensions import db
from platform_app.core.numbers import NotFiniteError, parse_finite
from platform_app.core.workspaces import current_workspace_id

MAX_UPLOAD_BYTES = 256 * 1024
MAX_IMPORT_ROWS = 500
MAX_DRIVE = 24 * 60

REQUIRED = ("name",)
OPTIONAL = (
    "price", "acres", "acreage", "drive_minutes", "drive_time", "drive",
    "notes", "status", "address", "county", "state",
)
ALLOWED = set(REQUIRED) | set(OPTIONAL)


class ImportLimitError(ValueError):
    """Hard reject for size or row caps. The message is safe to flash."""


def decode_upload(raw: bytes) -> str:
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ImportLimitError(
            f"CSV too large (max {MAX_UPLOAD_BYTES // 1024} KiB; got {len(raw)} bytes)"
        )
    return raw.decode("utf-8")


def _norm_header(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (name or "").strip().lower()).strip("_")


def _cell(row: dict, key: str) -> str:
    raw = row.get(key)
    if raw is None:
        return ""
    return str(raw).strip()


def _text(raw: str, limit: int):
    if not raw:
        return None
    if is_formula_like(raw):
        raw = "'" + raw
    return raw[:limit]


def _non_negative(cleaned: str, field: str, *, negative_message: str, finite_message: str):
    try:
        return parse_finite(cleaned, field=field, allow_negative=False)
    except NotFiniteError as exc:
        text = str(exc)
        if "must not be negative" in text:
            raise ValueError(negative_message) from None
        if "finite" in text:
            raise ValueError(finite_message) from None
        raise ValueError(f"{field} must be a number") from None


def _money(raw: str):
    if not raw:
        return None
    cleaned = raw.replace("$", "").replace(",", "").strip()
    return _non_negative(cleaned, "price", negative_message="price must be 0 or more",
                         finite_message="price must be a finite number")


def _acres(raw: str):
    if not raw:
        return None
    cleaned = re.sub(r"(?i)\s*(acres|acre|ac)\s*$", "", raw).replace(",", "").strip()
    return _non_negative(cleaned, "acres", negative_message="acres must be 0 or more",
                         finite_message="acres must be a finite number")


_MINUTES_RE = re.compile(r"(\d{1,4})\s*(?:m|min|mins|minutes?)?")
_HOURS_RE = re.compile(
    r"(\d{1,2}(?:\.\d{1,2})?)\s*(?:h|hr|hrs|hours?)(?:\s*(\d{1,2})\s*(?:m|min|mins|minutes?))?"
)
DRIVE_FORMAT = 'drive time must be whole minutes ("240") or hours and minutes ("4h 30m")'


def _drive(raw: str):
    """Whole minutes, or hours with optional minutes. Anything else is a ValueError."""
    if not raw:
        return None
    text = raw.strip().lower()
    match = _MINUTES_RE.fullmatch(text)
    if match:
        minutes = int(match.group(1))
    else:
        match = _HOURS_RE.fullmatch(text)
        if not match:
            raise ValueError(DRIVE_FORMAT)
        extra = int(match.group(2) or 0)
        if extra >= 60:
            raise ValueError(DRIVE_FORMAT)
        minutes = int(round(parse_finite(match.group(1), field="drive") * 60)) + extra
    if minutes < 0 or minutes > MAX_DRIVE:
        raise ValueError(f"drive time must be from 0 to {MAX_DRIVE} minutes")
    return minutes


def parse_listings_csv(text: str) -> tuple[list[dict], list[str]]:
    """Return (row dicts of fields to write, error messages). Does not touch the database."""
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(text))
    try:
        if not reader.fieldnames:
            return [], ["CSV has no header row"]
        raw_rows = list(reader)
    except csv.Error as exc:
        return [], [f"CSV could not be read: {exc}"]
    headers = [_norm_header(h) for h in reader.fieldnames if h and h.strip()]
    if "name" not in headers:
        return [], ["missing required column(s): name"]
    unknown = [h for h in headers if h not in ALLOWED]
    if len(raw_rows) > MAX_IMPORT_ROWS:
        raise ImportLimitError(f"too many rows (max {MAX_IMPORT_ROWS}; got {len(raw_rows)})")
    rows, errors = [], []
    for i, raw in enumerate(raw_rows, start=2):
        raw = {_norm_header(k): v for k, v in raw.items() if k}
        name = _text(_cell(raw, "name"), 200)
        if not name:
            errors.append(f"line {i}: name is required")
            continue
        try:
            fields = {"name": name}
            price = _money(_cell(raw, "price"))
            if price is not None:
                fields["price"] = price
            acres_raw = _cell(raw, "acres") or _cell(raw, "acreage")
            acres = _acres(acres_raw)
            if acres is not None:
                fields["acreage"] = acres
            drive_raw = _cell(raw, "drive_minutes") or _cell(raw, "drive_time") or _cell(raw, "drive")
            drive = _drive(drive_raw)
            if drive is not None:
                fields["drive_minutes"] = drive
            notes = _text(_cell(raw, "notes"), 5000)
            if notes is not None:
                fields["notes"] = notes
            for key, limit in (("address", 200), ("county", 200), ("state", 40)):
                value = _text(_cell(raw, key), limit)
                if value is not None:
                    fields[key] = value
            status = _cell(raw, "status").lower().replace(" ", "_")
            if status:
                if status not in STATUSES:
                    raise ValueError(f"status must be {', '.join(STATUSES)}")
                fields["status"] = status
        except ValueError as exc:
            errors.append(f"line {i}: {exc}")
            continue
        rows.append(fields)
    if unknown:
        errors.append(f"ignored unknown column(s): {', '.join(sorted(set(unknown)))}")
    return rows, errors


def _find(name: str, workspace_id: int):
    hits = [
        prop for prop in db.session.execute(
            db.select(Property).where(Property.workspace_id == workspace_id).order_by(Property.id)
        ).scalars()
        if prop.name.lower() == name.lower()
    ]
    if len(hits) > 1:
        return None, "more than one property with this name"
    return (hits[0] if hits else None), None


def import_listings_csv(text: str, *, commit: bool = True) -> dict:
    """Parse and upsert listings into the current workspace."""
    parsed, errors = parse_listings_csv(text)
    ws_id = current_workspace_id()
    added = updated = 0
    with change_context("import"):
        for fields in parsed:
            prop, problem = _find(fields["name"], ws_id)
            if problem:
                errors.append(f"{fields['name']}: {problem}")
                continue
            if prop is None:
                prop = Property(
                    workspace_id=ws_id,
                    status=fields.get("status", "watching"),
                    **{k: v for k, v in fields.items() if k != "status"},
                )
                db.session.add(prop)
                db.session.flush()
                added += 1
            else:
                for key, value in fields.items():
                    setattr(prop, key, value)
                updated += 1
    if commit:
        db.session.commit()
    return {"added": added, "updated": updated, "errors": errors}
