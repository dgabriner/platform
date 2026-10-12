"""CSV holdings import (Month 2): same column names as export where possible.

Members upload a UTF-8 CSV. Required columns: symbol, quantity. Optional: name, account,
cost_basis, target_weight, notes, series_id (must exist). Rows missing symbol or quantity
are skipped with an error note. quantity, cost_basis and target_weight
must be finite and not negative (core parse_finite: nan, inf and overflow are refused);
series_id must be a whole number of at least 1 (parse_int). Target weights are validated 0..100. No network.

Formula safety matches the transactions import for text cells: name, account and notes that a
spreadsheet would read as a formula (core.export.is_formula_like) are stored with a leading
single quote. A formula-like symbol is rejected. Numbers that do not parse are rejected.

Caps: max upload size and max data rows (see MAX_UPLOAD_BYTES / MAX_IMPORT_ROWS). Re-import
is idempotent: existing holdings in the current workspace are matched by symbol and account
(both case-insensitive) and updated in place. A blank account matches only a holding with no
account. A new account inserts another holding for that symbol. A blank account cell does not
guess when the symbol is already held in a named account. Symbols are upper-cased (C5).
Within one file, the last row for a symbol and account wins.
"""
import csv
import io
from collections import defaultdict

from platform_app.apps.portfolio.models.holding import (
    Holding, check_asset_class, check_label, check_target_weight,
)
from platform_app.core.export import is_formula_like
from platform_app.core.extensions import db
from platform_app.core.numbers import parse_finite, parse_int
from platform_app.core.models import Series
from platform_app.core.workspaces import current_workspace_id

REQUIRED = ("symbol", "quantity")
OPTIONAL = (
    "name", "account", "cost_basis", "target_weight", "notes", "series_id",
    "asset_class", "thesis_label",
)
ALLOWED = set(REQUIRED) | set(OPTIONAL)

# Fixture-friendly defaults (sample fixture is tiny; 500 rows / 256 KiB covers broker exports).
MAX_UPLOAD_BYTES = 256 * 1024  # 256 KiB
MAX_IMPORT_ROWS = 500


class ImportLimitError(ValueError):
    """Hard reject for size or row caps; message is safe to flash to the user."""


def decode_csv_upload(raw: bytes) -> str:
    """Validate byte size then decode UTF-8. Raises ImportLimitError or UnicodeDecodeError."""
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ImportLimitError(
            f"CSV too large (max {MAX_UPLOAD_BYTES // 1024} KiB; got {len(raw)} bytes)"
        )
    return raw.decode("utf-8")


def _cell(row: dict, key: str) -> str:
    raw = row.get(key)
    if raw is None:
        return ""
    return str(raw).strip()


def _finite_or_none(raw: str, field: str, *, allow_negative: bool = True):
    """Blank is None. Otherwise a finite number; nan, inf and overflow raise NotFiniteError."""
    if raw == "":
        return None
    return parse_finite(raw, field=field, allow_negative=allow_negative)


def _account_key(account) -> str:
    return (account or "").strip().lower()


def _as_text(raw: str, field: str, line: int, errors: list, limit: int | None = None):
    """Text cell, with a leading quote when a spreadsheet would treat it as a formula."""
    if not raw:
        return None
    text = raw
    if is_formula_like(text):
        errors.append(f"line {line}: {field} looked like a formula; stored as text with a leading quote")
        text = "'" + text
        if limit is not None:
            text = text[:limit]
    return text


def _resolve_holding(row, cands, errors):
    """The holding this row updates, "new" to insert, or None to skip."""
    key = _account_key(row["account"])
    if key:
        hits = [h for h in cands if _account_key(h.account) == key]
        if len(hits) > 1:
            errors.append(
                f"line {row['line']}: {row['symbol']} has {len(hits)} holdings in account "
                f"{row['account']!r}; merge them first")
            return None
        return hits[0] if hits else "new"
    blanks = [h for h in cands if not _account_key(h.account)]
    if len(blanks) > 1:
        errors.append(
            f"line {row['line']}: {row['symbol']} has {len(blanks)} holdings with no account; "
            "merge them first")
        return None
    if len(blanks) == 1:
        return blanks[0]
    if not cands:
        return "new"
    if len(cands) == 1:
        errors.append(
            f"line {row['line']}: {row['symbol']} is held in account {cands[0].account!r}; "
            "add an account column to update it")
    else:
        accounts = ", ".join(sorted(h.account or "(none)" for h in cands))
        errors.append(
            f"line {row['line']}: {row['symbol']} is held in {len(cands)} accounts ({accounts}); "
            "add an account column to choose one")
    return None


def parse_holdings_csv(text: str) -> tuple[list[dict], list[str]]:
    """Return (row dicts ready for Holding(...), error messages). Does not touch the DB.

    Raises ImportLimitError when the file has more than MAX_IMPORT_ROWS data rows.
    """
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return [], ["CSV has no header row"]
    headers = [h.strip() for h in reader.fieldnames if h]
    missing = [c for c in REQUIRED if c not in headers]
    if missing:
        return [], [f"missing required column(s): {', '.join(missing)}"]
    unknown = [h for h in headers if h not in ALLOWED and h not in ("id", "created_at", "updated_at")]
    raw_rows = list(reader)
    if len(raw_rows) > MAX_IMPORT_ROWS:
        raise ImportLimitError(
            f"too many rows (max {MAX_IMPORT_ROWS}; got {len(raw_rows)})"
        )
    rows, errors = [], []
    for i, raw in enumerate(raw_rows, start=2):
        symbol_raw = _cell(raw, "symbol")
        if symbol_raw and is_formula_like(symbol_raw):
            errors.append(f"line {i}: symbol looked like a formula")
            continue
        symbol = symbol_raw.upper()[:200]
        qty_s = _cell(raw, "quantity")
        if not symbol or not qty_s:
            errors.append(f"line {i}: symbol and quantity are required")
            continue
        try:
            quantity = parse_finite(qty_s, field="quantity", allow_negative=False)
        except ValueError as exc:
            errors.append(f"line {i}: {exc}")
            continue
        try:
            cost_basis = _finite_or_none(_cell(raw, "cost_basis"), "cost_basis", allow_negative=False)
            target_weight = check_target_weight(
                _finite_or_none(_cell(raw, "target_weight"), "target_weight", allow_negative=False))
            series_raw = _cell(raw, "series_id")
            series_id = parse_int(series_raw, field="series_id", min=1) if series_raw else None
        except ValueError as exc:
            errors.append(f"line {i}: {exc}")
            continue
        row = {
            "line": i,
            "symbol": symbol,
            "name": _as_text(_cell(raw, "name"), "name", i, errors, 200),
            "account": _as_text(_cell(raw, "account"), "account", i, errors, 200),
            "quantity": quantity,
            "cost_basis": cost_basis,
            "target_weight": target_weight,
            "notes": _as_text(_cell(raw, "notes"), "notes", i, errors),
            "series_id": series_id,
        }
        try:
            # Only when the header is present, so an older file does not clear labels.
            if "asset_class" in headers:
                row["asset_class"] = check_asset_class(_cell(raw, "asset_class") or None)
            if "thesis_label" in headers:
                row["thesis_label"] = check_label(_cell(raw, "thesis_label") or None, "thesis label")
        except ValueError as exc:
            errors.append(f"line {i}: {exc}")
            continue
        rows.append(row)
    if unknown:
        errors.append(f"ignored unknown column(s): {', '.join(sorted(unknown))}")
    return rows, errors


def import_holdings_csv(text: str, *, commit: bool = True) -> dict:
    """Parse and upsert holdings into the current workspace.

    Match key is symbol plus account within the workspace (case-insensitive). A different
    account inserts a new holding. Returns counts and errors. Raises ImportLimitError on
    row cap (via parse).
    """
    parsed, errors = parse_holdings_csv(text)
    added = 0
    updated = 0
    ws_id = current_workspace_id()
    symbols = {row["symbol"] for row in parsed}
    by_symbol = defaultdict(list)
    if symbols:
        for h in db.session.execute(
            Holding.scoped().where(db.func.upper(Holding.symbol).in_(symbols)).order_by(Holding.id)
        ).scalars():
            by_symbol[h.symbol.upper()].append(h)
    for row in parsed:
        sid = row.get("series_id")
        if sid is not None:
            exists = db.session.get(Series, sid)
            if exists is None:
                errors.append(f"symbol {row['symbol']}: series_id {sid} not found (left unlinked)")
                row = {**row, "series_id": None}
        hit = _resolve_holding(row, by_symbol.get(row["symbol"], []), errors)
        if hit is None:
            continue
        payload = {k: v for k, v in row.items() if k != "line"}
        if hit == "new":
            obj = Holding(workspace_id=ws_id, **payload)
            db.session.add(obj)
            by_symbol[row["symbol"]].append(obj)
            added += 1
        else:
            for key, value in payload.items():
                setattr(hit, key, value)
            updated += 1
    if commit and (added or updated):
        db.session.commit()
    return {
        "added": added,
        "updated": updated,
        "errors": errors,
        "parsed": len(parsed),
    }
