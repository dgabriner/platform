"""CSV transactions import (C5): buys, sells, dividends and fees per holding.

Members upload a UTF-8 CSV with columns date (YYYY-MM-DD), symbol, kind (buy, sell,
dividend, fee) and, by kind, quantity + price (buy, sell) or amount (dividend, fee). Optional:
notes. Same caps as the holdings import (import_csv.MAX_UPLOAD_BYTES, MAX_IMPORT_ROWS). No
network.

Formula safety: numbers and dates must parse as numbers and dates, symbols must match
SYMBOL_RE (so "=cmd" or "@x" is rejected), and a notes cell that a spreadsheet would read as a
formula (core.export.is_formula_like) is stored with a leading single quote, so it stays text
when exported again.

Holdings: rows are matched to holdings by exact symbol in the current workspace. A symbol
without a holding gets a new holding whose quantity is the net shares of its rows (buys minus
sells). Existing holdings are never changed; the returns view flags a quantity that differs
from the transactions.

Re-import is idempotent: a row equal to a stored row (holding, date, kind, quantity, price,
amount) is skipped, counted as a multiset so two identical rows in one file stay two rows.
"""
import csv
import io
import re
from collections import Counter
from datetime import date

from platform_app.apps.portfolio.import_csv import MAX_IMPORT_ROWS, ImportLimitError
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.models.transaction import Transaction, check_transaction
from platform_app.core.export import is_formula_like
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

REQUIRED = ("date", "symbol", "kind")
OPTIONAL = ("quantity", "price", "amount", "notes")
ALLOWED = set(REQUIRED) | set(OPTIONAL)
SYMBOL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,39}$")


def _cell(row: dict, key: str) -> str:
    raw = row.get(key)
    return "" if raw is None else str(raw).strip()


def _num(row: dict, key: str):
    raw = _cell(row, key)
    if raw == "":
        return None
    try:
        return float(raw)
    except ValueError:
        raise ValueError(f"{key} must be a number") from None


def _key(holding_id, d, kind, quantity, price, amount):
    r = lambda v: None if v is None else round(float(v), 6)  # noqa: E731
    return (holding_id, d, kind, r(quantity), r(price), r(amount))


def parse_transactions_csv(text: str) -> tuple[list[dict], list[str]]:
    """Return (row dicts with symbol and Transaction fields, error messages). No DB access.

    Raises ImportLimitError when the file has more than MAX_IMPORT_ROWS data rows."""
    text = text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return [], ["CSV has no header row"]
    headers = [h.strip() for h in reader.fieldnames if h]
    missing = [c for c in REQUIRED if c not in headers]
    if missing:
        return [], [f"missing required column(s): {', '.join(missing)}"]
    raw_rows = list(reader)
    if len(raw_rows) > MAX_IMPORT_ROWS:
        raise ImportLimitError(f"too many rows (max {MAX_IMPORT_ROWS}; got {len(raw_rows)})")
    rows, errors = [], []
    for i, raw in enumerate(raw_rows, start=2):
        symbol = _cell(raw, "symbol")
        if not SYMBOL_RE.match(symbol):
            errors.append(f"line {i}: symbol must be letters, digits, '.' or '-' (max 40)")
            continue
        try:
            d = date.fromisoformat(_cell(raw, "date"))
        except ValueError:
            errors.append(f"line {i}: date must be YYYY-MM-DD")
            continue
        try:
            kind, qty, price, amount = check_transaction(
                _cell(raw, "kind"), _num(raw, "quantity"), _num(raw, "price"), _num(raw, "amount"))
        except ValueError as exc:
            errors.append(f"line {i}: {exc}")
            continue
        notes = _cell(raw, "notes")[:5000] or None
        if notes and is_formula_like(notes):
            notes = "'" + notes
            errors.append(f"line {i}: notes looked like a formula; stored as text with a leading quote")
        rows.append({"symbol": symbol, "date": d, "kind": kind, "quantity": qty, "price": price,
                     "amount": amount, "notes": notes})
    unknown = sorted(h for h in headers if h not in ALLOWED and h != "id")
    if unknown:
        errors.append(f"ignored unknown column(s): {', '.join(unknown)}")
    return rows, errors


def import_transactions_csv(text: str, *, commit: bool = True) -> dict:
    """Parse and add transactions to the current workspace; see the module docstring."""
    parsed, errors = parse_transactions_csv(text)
    ws_id = current_workspace_id()
    symbols = {r["symbol"] for r in parsed}
    holdings = {}
    if symbols:
        holdings = {h.symbol: h for h in db.session.execute(
            Holding.scoped().where(Holding.symbol.in_(symbols))).scalars()}
    created = 0
    for sym in sorted(symbols - set(holdings)):
        net = sum((r["quantity"] if r["kind"] == "buy" else -r["quantity"])
                  for r in parsed if r["symbol"] == sym and r["kind"] in ("buy", "sell"))
        h = Holding(workspace_id=ws_id, symbol=sym, quantity=round(net, 6),
                    notes="Created by transactions import")
        db.session.add(h)
        holdings[sym] = h
        created += 1
    db.session.flush()
    ids = [h.id for h in holdings.values()]
    existing = Counter()
    if ids:
        for t in db.session.execute(Transaction.scoped().where(Transaction.holding_id.in_(ids))).scalars():
            existing[_key(t.holding_id, t.date, t.kind, t.quantity, t.price, t.amount)] += 1
    added = skipped = 0
    for r in parsed:
        h = holdings[r["symbol"]]
        k = _key(h.id, r["date"], r["kind"], r["quantity"], r["price"], r["amount"])
        if existing[k] > 0:
            existing[k] -= 1
            skipped += 1
            continue
        db.session.add(Transaction(workspace_id=ws_id, holding_id=h.id, date=r["date"], kind=r["kind"],
                                   quantity=r["quantity"], price=r["price"], amount=r["amount"],
                                   notes=r["notes"]))
        added += 1
    if commit:
        db.session.commit()
    return {"added": added, "skipped": skipped, "holdings_created": created,
            "errors": errors, "parsed": len(parsed)}
