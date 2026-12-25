"""Import a CSV export of Danny's master tracker Google Sheet (C7). No network, no Google API:
Danny (or the Real Estate bot) downloads the sheet as CSV and uploads it here.

Headers are matched without regard to case, spaces, underscores or punctuation, through the
aliases in HEADERS (for example "Asking Price", "List Price" or "price" all fill `price`).
Unknown columns are ignored (nothing from them is stored), so a sheet with extra columns imports
fine. That is also how no Zillow or MLS data gets in: there is no alias for MLS numbers,
Zestimates, descriptions, photos, days on market or broker remarks, so those columns are dropped. `name` is the only required column. Computed columns such as "Price/Acre" are ignored: the
app computes price per acre itself.

Cells:
* price "$450,000" or "450000"; acres "20", "20 ac" or "20 acres"; lat/lon in degrees;
* `status` goes to the shortlist status (new, watching, visited, passed) or the listing status
  (active, pending, sold, off_market) by its value; "stage" and "listing status" columns set
  each one directly (aliases in SHORTLIST_ALIASES and LISTING_ALIASES);
* `type` is listing or parcel; `updated` is YYYY-MM-DD or M/D/YYYY;
* the URL must start with http:// or https://. Nothing is ever fetched from it;
* text a spreadsheet would read as a formula (core.export.is_formula_like) is stored with a
  leading single quote, so it stays text when exported again.
An empty cell leaves the stored value as it is (an import never wipes a field). A row with a
bad cell is rejected with a line error; the other rows still import.

Matching (re-import is idempotent): a row's key is `ref:<id>` when the sheet has an id column,
else `apn:<county>:<apn>` when it has an APN, else `name:<name>`. The key is stored in
`source_ref`. A row updates the property of this workspace with the same key; when there is
none, it adopts the one manually added property with the same name (case-insensitive) and no
key yet; otherwise it creates a property. Two rows with the same key in one file: the second is
rejected. Properties missing from the file are left alone (the sheet may be filtered).

Every write goes through the Property mapper events (changes.py), labeled source "import" and
observed on the row's `updated` date (or today), so price drops, status changes and new
watch-area matches become alerts once the import commits.

Caps: MAX_UPLOAD_BYTES and MAX_IMPORT_ROWS (same as the portfolio imports).
"""
import csv
import io
import re
from datetime import date, datetime

from platform_app.apps.realestate.changes import change_context, set_observed_on
from platform_app.apps.realestate.models.change import Change
from platform_app.apps.realestate.models.property import KINDS, Property
from platform_app.core.export import is_formula_like
from platform_app.core.numbers import NotFiniteError, parse_finite
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

MAX_UPLOAD_BYTES = 256 * 1024
MAX_IMPORT_ROWS = 500

HEADERS = {
    "name": ("name", "property", "property name", "listing", "listing name", "title"),
    "ref": ("id", "row id", "ref", "key", "tracker id", "sheet id"),
    "kind": ("type", "kind", "property type"),
    "apn": ("apn", "parcel", "parcel number", "apn number", "parcel id"),
    "address": ("address", "street address", "location"),
    "county": ("county",),
    "state": ("state", "st"),
    "price": ("price", "asking price", "list price", "asking"),
    "acreage": ("acres", "acreage", "lot acres", "lot size acres", "size acres"),
    "stage": ("stage", "shortlist", "shortlist status", "pipeline"),
    "listing_status": ("listing status", "market status"),
    "status": ("status",),
    "latitude": ("lat", "latitude"),
    "longitude": ("lon", "lng", "long", "longitude"),
    "listing_url": ("url", "link", "listing url", "listing link"),
    "notes": ("notes", "comments", "note"),
    "updated": ("updated", "last updated", "date", "as of", "last checked", "updated on"),
}
SHORTLIST_ALIASES = {"new": "new", "watching": "watching", "watch": "watching", "watchlist": "watching",
                     "visited": "visited", "toured": "visited", "passed": "passed", "pass": "passed",
                     "rejected": "passed", "discovered": "discovered", "researching": "researching",
                     "research": "researching", "shortlisted": "shortlisted", "shortlist": "shortlisted",
                     "contacted": "contacted", "visit scheduled": "visit_scheduled",
                     "offer submitted": "offer_submitted", "offer": "offer_submitted",
                     "counteroffer": "counteroffer", "counter offer": "counteroffer",
                     "due diligence": "due_diligence", "closed": "closed"}
LISTING_ALIASES = {"active": "active", "for sale": "active", "pending": "pending",
                   "contingent": "pending", "under contract": "pending", "sold": "sold",
                   "closed": "sold", "off market": "off_market", "off_market": "off_market",
                   "withdrawn": "off_market", "expired": "off_market"}


class ImportLimitError(ValueError):
    """Size or row cap exceeded; the message is safe to show (HTTP 400)."""


def decode_upload(raw: bytes) -> str:
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ImportLimitError(f"CSV too large (max {MAX_UPLOAD_BYTES // 1024} KiB; got {len(raw)} bytes)")
    return raw.decode("utf-8")


def _norm_header(h: str) -> str:
    h = re.sub(r"[^a-z0-9]+", " ", (h or "").lower())
    return " ".join(h.split())


_ALIAS = {_norm_header(a): field for field, aliases in HEADERS.items() for a in aliases}


def _norm_value(v: str) -> str:
    return " ".join(re.sub(r"[_\-]+", " ", v.lower()).split())


def _text(v: str, max_len: int) -> str:
    v = v[:max_len]
    return "'" + v[: max_len - 1] if is_formula_like(v) else v


def _number(v: str, field: str, *, suffixes=()) -> float:
    s = v.strip().lower().replace(",", "").replace("$", "").strip()
    for suf in suffixes:
        if s.endswith(suf):
            s = s[: -len(suf)].strip()
            break
    allow_negative = field in ("latitude", "longitude")
    try:
        return parse_finite(s, field=field, allow_negative=allow_negative)
    except NotFiniteError as exc:
        text = str(exc)
        if "finite" in text or "must not be negative" in text:
            raise ValueError(f"{field} must be a finite number of 0 or more") from None
        raise ValueError(f"{field} must be a number (got {v[:40]!r})") from None


def _date(v: str) -> date:
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(v.strip(), fmt).date()
        except ValueError:
            continue
    raise ValueError(f"updated must be YYYY-MM-DD or M/D/YYYY (got {v[:20]!r})")


def parse_row(cells: dict) -> dict:
    """Field dict for one row (only non-empty cells), or ValueError naming the bad cell."""
    out = {}
    name = cells.get("name", "")
    if not name:
        raise ValueError("name is required")
    out["name"] = _text(name, 200)
    for f, n in (("address", 200), ("county", 200), ("state", 40), ("notes", 5000)):
        if cells.get(f):
            out[f] = _text(cells[f], n)
    if cells.get("apn"):
        apn = cells["apn"].strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\- .]{0,39}", apn):
            raise ValueError("apn must be letters, digits, dashes or dots (max 40)")
        out["apn"] = apn
    if cells.get("kind"):
        k = _norm_value(cells["kind"])
        if k not in KINDS:
            raise ValueError(f"type must be listing or parcel (got {cells['kind'][:20]!r})")
        out["kind"] = k
    if cells.get("price"):
        out["price"] = _number(cells["price"], "price")
    if cells.get("acreage"):
        out["acreage"] = _number(cells["acreage"], "acreage", suffixes=("acres", "acre", "ac"))
    for f, lo, hi in (("latitude", -90, 90), ("longitude", -180, 180)):
        if cells.get(f):
            v = _number(cells[f], f)
            if not lo <= v <= hi:
                raise ValueError(f"{f} must be between {lo} and {hi}")
            out[f] = v
    if ("latitude" in out) != ("longitude" in out):
        raise ValueError("latitude and longitude go together")
    for f, aliases, label in (("stage", SHORTLIST_ALIASES, "stage"),
                              ("listing_status", LISTING_ALIASES, "listing status")):
        if cells.get(f):
            v = aliases.get(_norm_value(cells[f]))
            if v is None:
                raise ValueError(f"unknown {label} {cells[f][:30]!r}")
            out["status" if f == "stage" else "listing_status"] = v
    if cells.get("status"):
        v = _norm_value(cells["status"])
        if v in SHORTLIST_ALIASES:
            out.setdefault("status", SHORTLIST_ALIASES[v])
        elif v in LISTING_ALIASES:
            out.setdefault("listing_status", LISTING_ALIASES[v])
        else:
            raise ValueError(f"unknown status {cells['status'][:30]!r}")
    if cells.get("listing_url"):
        url = cells["listing_url"].strip()
        if not url.lower().startswith(("https://", "http://")) or len(url) > 1000 or " " in url:
            raise ValueError("url must start with http:// or https:// (max 1000 characters)")
        out["listing_url"] = url
    if cells.get("updated"):
        out["source_updated_on"] = _date(cells["updated"])
    return out


def row_key(cells: dict, fields: dict) -> str:
    if cells.get("ref"):
        return "ref:" + cells["ref"].strip().lower()[:190]
    if fields.get("apn"):
        return f"apn:{(fields.get('county') or '').strip().lower()}:{fields['apn'].lower()}"[:200]
    return "name:" + fields["name"].strip().lower()[:190]


def parse_sheet_csv(text: str) -> tuple[list[tuple[int, dict, str]], list[str], list[str]]:
    """([(line, fields, key)], errors, ignored headers). No DB access. Raises ImportLimitError."""
    text = text.lstrip("\ufeff")
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        return [], ["CSV has no header row"], []
    cols, ignored = {}, []
    for i, h in enumerate(header):
        field = _ALIAS.get(_norm_header(h))
        if field is None or field in cols.values():
            if (h or "").strip():
                ignored.append(h.strip()[:60])
            continue
        cols[i] = field
    if "name" not in cols.values():
        return [], ["CSV needs a name column (for example Name or Property)"], ignored
    rows, errors, seen = [], [], {}
    n = 0
    for raw in reader:
        if not any((c or "").strip() for c in raw):
            continue
        n += 1
        if n > MAX_IMPORT_ROWS:
            raise ImportLimitError(f"Too many rows (max {MAX_IMPORT_ROWS})")
        line = reader.line_num
        cells = {f: (raw[i].strip() if i < len(raw) and raw[i] else "") for i, f in cols.items()}
        try:
            fields = parse_row(cells)
        except ValueError as exc:
            errors.append(f"line {line}: {exc}")
            continue
        key = row_key(cells, fields)
        if key in seen:
            errors.append(f"line {line}: same row as line {seen[key]} ({key.split(':', 1)[0]} match)")
            continue
        seen[key] = line
        rows.append((line, fields, key))
    return rows, errors, ignored


def _find(key: str, name: str, ws: int):
    prop = db.session.execute(db.select(Property).where(
        Property.workspace_id == ws, Property.source_ref == key)).scalars().first()
    if prop is not None:
        return prop, None
    same = db.session.execute(db.select(Property).where(
        Property.workspace_id == ws, Property.source_ref.is_(None),
        db.func.lower(Property.name) == name.strip().lower()).limit(2)).scalars().all()
    if len(same) > 1:
        return None, f"two properties named {name[:60]!r} already exist; add an id column"
    return (same[0] if same else None), None


def import_sheet_csv(text: str, *, workspace_id: int | None = None, commit: bool = True) -> dict:
    """Parse and apply a tracker CSV in the current (or given) workspace. Returns counts:
    created, updated, unchanged, errors, ignored_columns, alerts (new alerting changes)."""
    ws = workspace_id or current_workspace_id()
    rows, errors, ignored = parse_sheet_csv(text)
    last_id = db.session.execute(db.select(db.func.max(Change.id))).scalar() or 0
    out = {"created": 0, "updated": 0, "unchanged": 0, "errors": errors, "ignored_columns": ignored}
    with change_context("import"):
        for line, fields, key in rows:
            prop, problem = _find(key, fields["name"], ws)
            if problem:
                errors.append(f"line {line}: {problem}")
                continue
            set_observed_on(fields.get("source_updated_on"))
            if prop is None:
                prop = Property(workspace_id=ws, source="sheet", source_ref=key, **fields)
                db.session.add(prop)
                db.session.flush()
                out["created"] += 1
                continue
            changed = False
            for k, v in {**fields, "source": "sheet", "source_ref": key}.items():
                if getattr(prop, k) != v:
                    setattr(prop, k, v)
                    changed = True
            if changed:
                db.session.flush()
                out["updated"] += 1
            else:
                out["unchanged"] += 1
        set_observed_on(None)
    out["alerts"] = db.session.execute(db.select(db.func.count(Change.id)).where(
        Change.id > last_id, Change.workspace_id == ws, Change.alert.is_(True))).scalar() or 0
    if commit:
        db.session.commit()
    return out
