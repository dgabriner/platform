"""Share ledger checks for transactions (C5 respin): no sell may take a holding below zero.

Trades of one holding are replayed in date order, buys first within a day (then dividends and
fees, then sells), so a same-day buy and sell in either file order is fine, while a sell dated
before its buy (a partial broker export) or a plain oversell is caught. Stored rows are always
applied; only new sells are rejected, so legacy data that is already negative does not block
every new sell (the returns view flags it instead).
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


def check_new_trades(stored, new):
    """Split `new` rows (objects or dicts with date, kind, quantity) into (accepted, rejected).

    A new sell is rejected when adding it makes the lowest running balance go below zero (or
    lower than stored data alone already was). New buys, dividends and fees are always accepted.
    Returns lists of the original `new` items, accepted keeping their order."""
    def ns(x):
        return x if not isinstance(x, dict) else SimpleNamespace(**x)
    stored = [ns(t) for t in stored if ns(t).kind in ("buy", "sell")]
    pairs = [(x, ns(x)) for x in new]
    base = stored + [t for _, t in pairs if t.kind != "sell"]
    floor = min(0.0, _balances(base)[0])
    accepted_sells, rejected = [], []
    for x, t in sorted((p for p in pairs if p[1].kind == "sell"), key=lambda p: p[1].date):
        low, _ = _balances(base + accepted_sells + [t])
        if low < floor - TOLERANCE:
            rejected.append(x)
        else:
            accepted_sells.append(t)
    rejected_ids = {id(x) for x in rejected}
    return [x for x, _ in pairs if id(x) not in rejected_ids], rejected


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
