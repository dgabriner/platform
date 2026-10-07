"""CSV holdings import (Month 2): same column names as export where possible.

Members upload a UTF-8 CSV. Required columns: symbol, quantity. Optional: name, account,
cost_basis, target_weight, notes, series_id (must exist). Rows missing symbol or quantity
are skipped with an error note. Target weights are validated 0..100. No network.
"""
import csv
import io

from platform_app.apps.portfolio.models.holding import Holding, check_target_weight
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

REQUIRED = ("symbol", "quantity")
OPTIONAL = ("name", "account", "cost_basis", "target_weight", "notes", "series_id")
ALLOWED = set(REQUIRED) | set(OPTIONAL)


def _cell(row: dict, key: str) -> str:
    raw = row.get(key)
    if raw is None:
        return ""
    return str(raw).strip()


def _float_or_none(raw: str):
    if raw == "":
        return None
    return float(raw)


def parse_holdings_csv(text: str) -> tuple[list[dict], list[str]]:
    """Return (row dicts ready for Holding(...), error messages). Does not touch the DB."""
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
    rows, errors = [], []
    for i, raw in enumerate(reader, start=2):
        symbol = _cell(raw, "symbol")
        qty_s = _cell(raw, "quantity")
        if not symbol or not qty_s:
            errors.append(f"line {i}: symbol and quantity are required")
            continue
        try:
            quantity = float(qty_s)
        except ValueError:
            errors.append(f"line {i}: quantity must be a number")
            continue
        try:
            cost_basis = _float_or_none(_cell(raw, "cost_basis"))
            target_weight = check_target_weight(_float_or_none(_cell(raw, "target_weight")))
            series_raw = _cell(raw, "series_id")
            series_id = int(series_raw) if series_raw else None
        except ValueError as exc:
            errors.append(f"line {i}: {exc}")
            continue
        rows.append({
            "symbol": symbol[:200],
            "name": (_cell(raw, "name") or None),
            "account": (_cell(raw, "account") or None),
            "quantity": quantity,
            "cost_basis": cost_basis,
            "target_weight": target_weight,
            "notes": (_cell(raw, "notes") or None),
            "series_id": series_id,
        })
    if unknown:
        errors.append(f"ignored unknown column(s): {', '.join(sorted(unknown))}")
    return rows, errors


def import_holdings_csv(text: str, *, commit: bool = True) -> dict:
    """Parse and insert holdings into the current workspace. Returns counts and errors."""
    from platform_app.core.models import Series

    parsed, errors = parse_holdings_csv(text)
    added = 0
    ws_id = current_workspace_id()
    for row in parsed:
        sid = row.get("series_id")
        if sid is not None:
            exists = db.session.get(Series, sid)
            if exists is None:
                errors.append(f"symbol {row['symbol']}: series_id {sid} not found (left unlinked)")
                row = {**row, "series_id": None}
        db.session.add(Holding(workspace_id=ws_id, **row))
        added += 1
    if commit and added:
        db.session.commit()
    return {"added": added, "errors": errors, "parsed": len(parsed)}
