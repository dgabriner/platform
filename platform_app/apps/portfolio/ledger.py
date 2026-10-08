"""Share ledger checks for transactions (C5 respin, C5b): no sell and no delete may take a holding
below zero shares on any date.

Trades of one holding are replayed in date order, buys first within a day (then dividends and
fees, then sells), so a same-day buy and sell in either file order is fine, while a sell dated
before its buy (a partial broker export) or a plain oversell is caught. Stored rows are always
applied; only new sells are rejected, so legacy data that is already negative does not block
every new sell (the returns view flags it instead).

C5b: positions are compared date by date, not by the overall low, so a stored low earlier in
the history no longer hides a new sell that goes negative later; and deleting a buy goes through
the same check (page, API and admin).
"""
from types import SimpleNamespace

TOLERANCE = 1e-9
_DAY_ORDER = {"buy": 0, "dividend": 1, "fee": 1, "sell": 2}


def normalize_symbol(symbol: str | None) -> str:
    """Symbols are stored upper case, so "aapl" matches "AAPL"."""
    return (symbol or "").strip().upper()


def _balances(trades):
    """Running share count after each trade, replayed in ledger order; returns (min, final)."""
    shares, low = 0.0, 0.0
    for i, t in sorted(enumerate(trades), key=lambda p: (p[1].date, _DAY_ORDER.get(p[1].kind, 1), p[0])):
        if t.kind == "buy":
            shares += float(t.quantity)
        elif t.kind == "sell":
            shares -= float(t.quantity)
        low = min(low, shares)
    return low, shares


def _ns(x):
    return x if not isinstance(x, dict) else SimpleNamespace(**x)


def _positions(trades) -> dict:
    """End-of-day share position on each trade date, buys first within a day (C5b). Within a
    day buys come first, so the end of the day is that day's lowest point."""
    deltas = {}
    for t in map(_ns, trades):
        if t.kind == "buy":
            deltas[t.date] = deltas.get(t.date, 0.0) + float(t.quantity)
        elif t.kind == "sell":
            deltas[t.date] = deltas.get(t.date, 0.0) - float(t.quantity)
    out, shares = {}, 0.0
    for d in sorted(deltas):
        shares += deltas[d]
        out[d] = shares
    return out


def worsens(before, after) -> bool:
    """True when the `after` ledger is below min(0, `before`) on any date of either ledger.

    Compared date by date (C5b fix): a clean holding may never dip below zero, and a holding
    that is already negative (legacy data) may never get more negative on any date."""
    pos_b, pos_a = _positions(before), _positions(after)
    shares_b = shares_a = 0.0
    for d in sorted(set(pos_b) | set(pos_a)):
        shares_b = pos_b.get(d, shares_b)
        shares_a = pos_a.get(d, shares_a)
        if shares_a < min(0.0, shares_b) - TOLERANCE:
            return True
    return False


def check_new_trades(stored, new):
    """Split `new` rows (objects or dicts with date, kind, quantity) into (accepted, rejected).

    Stored trades plus new buys, dividends and fees form the baseline. New sells are tried in
    date order; one is rejected when, with it merged in, the position on any date falls below
    min(0, baseline position on that date) (see worsens). Accepted sells join the baseline.
    Returns lists of the original `new` items, accepted keeping their order."""
    stored = [_ns(t) for t in stored if _ns(t).kind in ("buy", "sell")]
    pairs = [(x, _ns(x)) for x in new]
    base = stored + [t for _, t in pairs if t.kind != "sell"]
    rejected = []
    for x, t in sorted((p for p in pairs if p[1].kind == "sell"), key=lambda p: p[1].date):
        if worsens(base, base + [t]):
            rejected.append(x)
        else:
            base = base + [t]
    rejected_ids = {id(x) for x in rejected}
    return [x for x, _ in pairs if id(x) not in rejected_ids], rejected


def delete_error(txn) -> str | None:
    """Message when deleting `txn` would take its holding below min(0, current position) on any
    date (C5b). Only buys can do that; sells, dividends and fees always delete."""
    if txn.kind != "buy":
        return None
    from platform_app.apps.portfolio.models.transaction import Transaction
    from platform_app.core.extensions import db
    stored = db.session.execute(db.select(Transaction).where(Transaction.holding_id == txn.holding_id)).scalars().all()
    if not worsens(stored, [t for t in stored if t.id != txn.id]):
        return None
    symbol = txn.holding.symbol if txn.holding is not None else "the holding"
    return (f"deleting the buy of {float(txn.quantity):g} {symbol} on {txn.date.isoformat()} would take "
            f"the holding below zero shares; delete the later sells first")


def net_shares(trades) -> float:
    return _balances([t if not isinstance(t, dict) else SimpleNamespace(**t) for t in trades
                      if (t["kind"] if isinstance(t, dict) else t.kind) in ("buy", "sell")])[1]


def oversell_message(symbol, t) -> str:
    return (f"sell of {float(t.quantity):g} {symbol} on {t.date.isoformat()} would take the holding "
            f"below zero shares")


def sell_error(holding, d, kind, quantity) -> str | None:
    """Message when a new trade on a stored holding would oversell it (API and page form)."""
    if kind != "sell":
        return None
    from platform_app.apps.portfolio.models.transaction import Transaction
    from platform_app.core.extensions import db
    stored = db.session.execute(db.select(Transaction).where(Transaction.holding_id == holding.id)).scalars().all()
    new = SimpleNamespace(date=d, kind=kind, quantity=quantity)
    _accepted, rejected = check_new_trades(stored, [new])
    return oversell_message(holding.symbol, new) if rejected else None
