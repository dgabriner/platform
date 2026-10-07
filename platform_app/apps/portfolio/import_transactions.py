"""CSV transactions import (C5): buys, sells, dividends and fees per holding.

Members upload a UTF-8 CSV with columns date (YYYY-MM-DD), symbol, kind (buy, sell,
dividend, fee) and, by kind, quantity + price (buy, sell) or amount (dividend, fee). Optional:
notes and account. Same caps as the holdings import (import_csv.MAX_UPLOAD_BYTES, MAX_IMPORT_ROWS). No
network.

Formula safety: numbers and dates must parse as numbers and dates, symbols must match
SYMBOL_RE (so "=cmd" or "@x" is rejected), and a notes cell that a spreadsheet would read as a
formula (core.export.is_formula_like) is stored with a leading single quote, so it stays text
when exported again.

Holdings: symbols are upper-cased and matched to holdings of the current workspace without
regard to case. A row with an `account` cell goes to the holding with that account (or to the
only holding of the symbol when that one has no account), else it starts a new holding. A row
without one goes to the only holding of the symbol; when the symbol is held in more than one
account the row is rejected with a line error asking for the account column. A symbol without a holding gets a new holding whose quantity is the net
shares of its accepted rows; a holding is never created at zero or fewer shares. Existing
holdings are never changed; the returns view flags a quantity that differs from the transactions.

Shares never go below zero: each holding's stored and new trades are replayed in date order,
buys first within a day (ledger.check_new_trades), and a sell that would go below zero is
rejected with a line error. The API and the page form apply the same check.

Re-import is idempotent: a row equal to a stored row (holding, date, kind, quantity, price,
amount) is skipped, counted as a multiset so two identical rows in one file stay two rows.
"""
import csv
import io
import re
from collections import Counter
from types import SimpleNamespace
from datetime import date

from platform_app.apps.portfolio.import_csv import MAX_IMPORT_ROWS, ImportLimitError
from platform_app.apps.portfolio.ledger import (
    TOLERANCE, check_new_trades, net_shares, normalize_symbol, oversell_message,
)
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.models.transaction import Transaction, check_transaction
from platform_app.core.export import is_formula_like
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

REQUIRED = ("date", "symbol", "kind")
OPTIONAL = ("quantity", "price", "amount", "notes", "account")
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
        symbol = normalize_symbol(_cell(raw, "symbol"))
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
        rows.append({"line": i, "symbol": symbol, "account": _cell(raw, "account")[:200] or None,
                     "date": d, "kind": kind, "quantity": qty, "price": price, "amount": amount,
                     "notes": notes})
    unknown = sorted(h for h in headers if h not in ALLOWED and h != "id")
    if unknown:
        errors.append(f"ignored unknown column(s): {', '.join(unknown)}")
    return rows, errors


def _resolve(rows, by_symbol, errors):
    """Map each row to an existing holding or a new-holding key (symbol, account)."""
    groups = {}
    for r in rows:
        cands = by_symbol.get(r["symbol"], [])
        if r["account"]:
            hits = [h for h in cands if (h.account or "").strip().lower() == r["account"].lower()]
            target = hits[0] if len(hits) == 1 else None
            if len(hits) > 1:
                errors.append(f"line {r['line']}: {r['symbol']} has {len(hits)} holdings in account "
                              f"{r['account']!r}; merge them first")
                continue
            if target is None and len(cands) == 1 and not (cands[0].account or "").strip():
                target = cands[0]   # the only holding has no account: use it
            target = target or ("new", r["symbol"], r["account"])
        elif len(cands) > 1:
            accounts = ", ".join(sorted(h.account or "(none)" for h in cands))
            errors.append(f"line {r['line']}: {r['symbol']} is held in {len(cands)} accounts ({accounts}); "
                          "add an account column to choose one")
            continue
        else:
            target = cands[0] if cands else ("new", r["symbol"], None)
        groups.setdefault(target if isinstance(target, tuple) else ("id", target.id), (target, []))[1].append(r)
    return list(groups.values())


def import_transactions_csv(text: str, *, commit: bool = True) -> dict:
    """Parse and add transactions to the current workspace; see the module docstring."""
    parsed, errors = parse_transactions_csv(text)
    ws_id = current_workspace_id()
    by_symbol = {}
    symbols = {r["symbol"] for r in parsed}
    if symbols:
        for h in db.session.execute(Holding.scoped().where(db.func.upper(Holding.symbol).in_(symbols))
                                    .order_by(Holding.id)).scalars():
            by_symbol.setdefault(normalize_symbol(h.symbol), []).append(h)
    groups = _resolve(parsed, by_symbol, errors)
    ids = [t.id for t, _ in groups if not isinstance(t, tuple)]
    stored = {}
    if ids:
        for t in db.session.execute(Transaction.scoped().where(Transaction.holding_id.in_(ids))).scalars():
            stored.setdefault(t.holding_id, []).append(t)
    added = skipped = created = rejected = 0
    for target, rows in groups:
        is_new = isinstance(target, tuple)
        have = [] if is_new else stored.get(target.id, [])
        existing = Counter(_key(None, t.date, t.kind, t.quantity, t.price, t.amount) for t in have)
        fresh = []
        for r in rows:
            k = _key(None, r["date"], r["kind"], r["quantity"], r["price"], r["amount"])
            if existing[k] > 0:
                existing[k] -= 1
                skipped += 1
            else:
                fresh.append(r)
        accepted, bad = check_new_trades(have, fresh)
        for r in bad:
            errors.append(f"line {r['line']}: {oversell_message(r['symbol'], SimpleNamespace(**r))}")
        rejected += len(bad)
        if not accepted:
            continue
        if is_new:
            net = net_shares(accepted)
            if net <= TOLERANCE:
                lines = ", ".join(str(r["line"]) for r in accepted)
                errors.append(f"line(s) {lines}: {target[1]} would have {net:g} shares after these rows; "
                              "no holding created")
                rejected += len(accepted)
                continue
            holding = Holding(workspace_id=ws_id, symbol=target[1], account=target[2], quantity=round(net, 6),
                              notes="Created by transactions import")
            db.session.add(holding)
            db.session.flush()
            created += 1
        else:
            holding = target
        for r in accepted:
            db.session.add(Transaction(workspace_id=ws_id, holding_id=holding.id, date=r["date"], kind=r["kind"],
                                       quantity=r["quantity"], price=r["price"], amount=r["amount"],
                                       notes=r["notes"]))
            added += 1
    if commit:
        db.session.commit()
    return {"added": added, "skipped": skipped, "holdings_created": created, "rejected": rejected,
            "errors": errors, "parsed": len(parsed)}
