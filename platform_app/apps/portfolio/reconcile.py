"""Compare snapshot quantities with the transaction ledger. Never rewrite either side."""
from datetime import date

from platform_app.apps.portfolio.ledger import net_shares
from platform_app.core.numbers import finite

TOLERANCE = 1e-6


def reconcile_holding(holding, txns, *, as_of: date | None = None) -> dict:
    """Snapshot quantity, ledger quantity, and the difference.

    A holding with no transactions has ledger quantity None. quantity_source records
    which figure the user treats as primary; both figures stay visible.
    """
    snapshot = finite(holding.quantity)
    dated = [t for t in txns if as_of is None or t.date <= as_of]
    ledger = net_shares(dated) if dated else None
    delta = None if snapshot is None or ledger is None else snapshot - ledger
    mismatch = delta is not None and abs(delta) > TOLERANCE
    return {
        "holding": holding,
        "symbol": holding.symbol,
        "account": holding.account,
        "snapshot_quantity": snapshot,
        "ledger_quantity": ledger,
        "delta": delta,
        "mismatch": mismatch,
        "quantity_source": holding.quantity_source or "snapshot",
        "has_ledger": bool(dated),
    }


def reconcile_book(holdings, txns, *, as_of: date | None = None) -> dict:
    by_holding = {}
    for txn in txns:
        by_holding.setdefault(txn.holding_id, []).append(txn)
    rows = [reconcile_holding(h, by_holding.get(h.id, []), as_of=as_of) for h in holdings]
    return {
        "rows": rows,
        "mismatch_count": sum(1 for r in rows if r["mismatch"]),
        "ledger_count": sum(1 for r in rows if r["has_ledger"]),
        "snapshot_only": sum(1 for r in rows if not r["has_ledger"]),
    }
