"""CSV adapters for native, generic brokerage, and crypto exports.

Preview never writes. Confirm uses the existing transactions importer after the adapter
normalizes rows to date, symbol, kind, quantity, price, amount, account.
"""
import csv
import io
from datetime import date, datetime

from platform_app.apps.portfolio.import_csv import MAX_IMPORT_ROWS, ImportLimitError
from platform_app.apps.portfolio.import_transactions import parse_transactions_csv
from platform_app.apps.portfolio.ledger import normalize_symbol
from platform_app.core.numbers import NotFiniteError, parse_finite

BROKER_ACTIONS = {
    "buy": "buy", "bought": "buy", "purchase": "buy",
    "sell": "sell", "sold": "sell",
    "dividend": "dividend", "div": "dividend", "qualified dividend": "dividend",
    "fee": "fee", "commission": "fee",
}
CRYPTO_ACTIONS = {
    "buy": "buy", "bought": "buy",
    "sell": "sell", "sold": "sell",
    "reward": "dividend", "staking reward": "dividend", "interest": "dividend",
    "fee": "fee",
}


def _headers(text):
    text = text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip() for h in (reader.fieldnames or []) if h]
    return text, reader, headers


def detect_format(headers) -> str:
    lower = {h.lower() for h in headers}
    if {"date", "symbol", "kind"} <= lower:
        return "native"
    if {"date", "action", "symbol"} <= lower or {"run date", "action", "symbol"} <= lower:
        return "brokerage"
    if {"timestamp", "transaction type", "asset"} <= lower:
        return "crypto"
    return "unknown"


def _parse_date(raw):
    raw = (raw or "").strip()
    if not raw:
        raise ValueError("date is required")
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(raw[:19] if "T" in raw or " " in raw else raw, fmt).date()
        except ValueError:
            continue
    try:
        return date.fromisoformat(raw[:10])
    except ValueError as exc:
        raise ValueError("date must be YYYY-MM-DD or MM/DD/YYYY") from exc


def _num(raw, field):
    raw = "" if raw is None else str(raw).strip().replace(",", "").replace("$", "")
    if raw == "":
        return None
    try:
        return parse_finite(raw, field=field)
    except NotFiniteError as exc:
        raise ValueError(str(exc)) from exc


def _cell(row, *names):
    lower = {str(k).strip().lower(): v for k, v in row.items() if k}
    for name in names:
        if name in lower and str(lower[name]).strip():
            return str(lower[name]).strip()
    return ""


def parse_brokerage_csv(text: str):
    text, reader, headers = _headers(text)
    raw_rows = list(reader)
    if len(raw_rows) > MAX_IMPORT_ROWS:
        raise ImportLimitError(f"too many rows (max {MAX_IMPORT_ROWS}; got {len(raw_rows)})")
    rows, errors = [], []
    for i, raw in enumerate(raw_rows, start=2):
        try:
            d = _parse_date(_cell(raw, "date", "run date"))
            action = _cell(raw, "action").lower()
            kind = BROKER_ACTIONS.get(action)
            if not kind:
                raise ValueError(f"unsupported action {action!r}")
            symbol = normalize_symbol(_cell(raw, "symbol"))
            qty = _num(_cell(raw, "quantity"), "quantity")
            price = _num(_cell(raw, "price"), "price")
            amount = _num(_cell(raw, "amount", "fees"), "amount")
            account = _cell(raw, "account") or None
            if kind in ("buy", "sell"):
                if qty is None or price is None:
                    raise ValueError("buy and sell need quantity and price")
                rows.append({"line": i, "symbol": symbol, "account": account, "date": d,
                             "kind": kind, "quantity": abs(qty), "price": abs(price),
                             "amount": None, "notes": None})
            else:
                if amount is None:
                    raise ValueError(f"{kind} needs amount")
                rows.append({"line": i, "symbol": symbol, "account": account, "date": d,
                             "kind": kind, "quantity": None, "price": None,
                             "amount": abs(amount), "notes": None})
        except ValueError as exc:
            errors.append(f"line {i}: {exc}")
    return rows, errors


def parse_crypto_csv(text: str):
    text, reader, headers = _headers(text)
    raw_rows = list(reader)
    if len(raw_rows) > MAX_IMPORT_ROWS:
        raise ImportLimitError(f"too many rows (max {MAX_IMPORT_ROWS}; got {len(raw_rows)})")
    rows, errors = [], []
    for i, raw in enumerate(raw_rows, start=2):
        try:
            d = _parse_date(_cell(raw, "timestamp", "date"))
            action = _cell(raw, "transaction type", "type").lower()
            kind = CRYPTO_ACTIONS.get(action)
            if not kind:
                raise ValueError(f"unsupported transaction type {action!r}")
            symbol = normalize_symbol(_cell(raw, "asset", "symbol"))
            qty = _num(_cell(raw, "quantity transacted", "quantity"), "quantity")
            price = _num(_cell(raw, "spot price at transaction", "price"), "price")
            fee = _num(_cell(raw, "fees", "fee"), "fee")
            account = _cell(raw, "account") or None
            if kind in ("buy", "sell"):
                if qty is None or price is None:
                    raise ValueError("buy and sell need quantity and price")
                rows.append({"line": i, "symbol": symbol, "account": account, "date": d,
                             "kind": kind, "quantity": abs(qty), "price": abs(price),
                             "amount": None, "notes": None})
            else:
                amount = fee if kind == "fee" else (qty if qty is not None else fee)
                if amount is None:
                    raise ValueError(f"{kind} needs an amount")
                rows.append({"line": i, "symbol": symbol, "account": account, "date": d,
                             "kind": kind, "quantity": None, "price": None,
                             "amount": abs(amount), "notes": None})
        except ValueError as exc:
            errors.append(f"line {i}: {exc}")
    return rows, errors


def preview_csv(text: str) -> dict:
    """Detect format, parse, and mark in-file duplicates. No database writes."""
    _text, _reader, headers = _headers(text)
    fmt = detect_format(headers)
    if fmt == "native":
        rows, errors = parse_transactions_csv(text)
    elif fmt == "brokerage":
        rows, errors = parse_brokerage_csv(text)
    elif fmt == "crypto":
        rows, errors = parse_crypto_csv(text)
    else:
        return {"format": "unknown", "rows": [], "errors": [
            "unrecognized CSV headers; use native, brokerage, or crypto columns"],
                "duplicates": 0}
    seen = {}
    duplicates = 0
    for row in rows:
        key = (row.get("date"), row.get("symbol"), row.get("kind"), row.get("quantity"),
               row.get("price"), row.get("amount"), row.get("account"))
        if key in seen:
            row["duplicate"] = True
            duplicates += 1
        else:
            row["duplicate"] = False
            seen[key] = row["line"]
    return {"format": fmt, "rows": rows, "errors": errors, "duplicates": duplicates}


def rows_to_native_csv(rows) -> str:
    """Turn preview rows into the native transactions CSV the existing importer accepts."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["date", "symbol", "kind", "quantity", "price", "amount", "account"])
    for row in rows:
        if row.get("duplicate"):
            continue
        writer.writerow([
            row["date"].isoformat(), row["symbol"], row["kind"],
            "" if row.get("quantity") is None else row["quantity"],
            "" if row.get("price") is None else row["price"],
            "" if row.get("amount") is None else row["amount"],
            row.get("account") or "",
        ])
    return out.getvalue()
