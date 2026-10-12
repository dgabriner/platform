"""Performance from the transaction ledger. Pure functions; no database.

Chart gain is unrealized only: market value minus remaining cost basis.
Realized gain, dividends, and fees are on the snapshot, not inside that chart gain.

A holding with no transactions is a constant position: quantity times price, and
cost equals quantity times the per-share cost basis. When the holding has any
transactions, the ledger wins and the stored quantity is not added on top.
Non-finite numbers are ignored.
"""
from datetime import date

from platform_app.core.numbers import finite


def snapshot_dates(dates, must_keep, cap=80):
    """Sorted unique dates, thinned to about `cap`, always keeping `must_keep`.

    Trade dates and the as-of date are never dropped. If those already exceed
    `cap`, the result is longer than `cap`.
    """
    must = {d for d in must_keep if d is not None}
    ordered = sorted({d for d in dates if d is not None} | must)
    if len(ordered) <= cap:
        return ordered
    optional = [d for d in ordered if d not in must]
    room = cap - len(must)
    if room <= 0 or not optional:
        return sorted(must)
    if len(optional) <= room:
        return ordered
    step = len(optional) / room
    picked = {optional[min(len(optional) - 1, int(i * step))] for i in range(room)}
    return sorted(picked | must)


def position_snapshot(txns, price, as_of, *, quantity=None, cost_basis=None):
    """Average-cost snapshot for one holding on `as_of`.

    `txns` is every transaction for this holding (any date). An empty list means
    there is no ledger, so quantity and per-share cost basis describe the position.
    """
    shares = 0.0
    cost = 0.0
    bought = 0.0
    proceeds = 0.0
    realized = 0.0
    dividends = 0.0
    fees = 0.0
    oversold = False
    if not txns:
        qty = finite(quantity)
        per_share = finite(cost_basis)
        if qty is not None and qty > 0:
            shares = qty
            if per_share is not None:
                cost = qty * per_share
                bought = cost
    else:
        for txn in sorted(txns, key=lambda t: (t.date, getattr(t, "id", 0) or 0)):
            if txn.date > as_of:
                break
            kind = txn.kind
            if kind == "buy":
                qty = finite(txn.quantity)
                px = finite(txn.price)
                if qty is None or qty <= 0 or px is None:
                    continue
                shares += qty
                cost += qty * px
                bought += qty * px
            elif kind == "sell":
                qty = finite(txn.quantity)
                px = finite(txn.price)
                if qty is None or qty <= 0 or px is None:
                    continue
                if qty > shares + 1e-9:
                    oversold = True
                sold = min(qty, shares)
                if sold <= 0 or shares <= 0:
                    continue
                average = cost / shares
                realized += sold * px - sold * average
                proceeds += sold * px
                cost -= sold * average
                shares -= sold
                if shares <= 1e-9:
                    shares = 0.0
                    cost = 0.0
            elif kind == "dividend":
                amount = finite(txn.amount)
                if amount is not None:
                    dividends += amount
            elif kind == "fee":
                amount = finite(txn.amount)
                if amount is not None:
                    fees += amount
    mark = finite(price)
    if shares <= 1e-12:
        shares = 0.0
        cost = 0.0
    value = None if mark is None else shares * mark
    unrealized = None if value is None else value - cost
    gain = None if value is None else value + proceeds + dividends - bought - fees
    return {
        "shares": shares,
        "cost_basis": cost,
        "price": mark,
        "value": value,
        "unrealized": unrealized,
        "realized": realized,
        "dividends": dividends,
        "fees": fees,
        "proceeds": proceeds,
        "bought": bought,
        "oversold": oversold,
        "gain": gain,
    }


def portfolio_points(holdings, txns, price_on, dates):
    """One point per date: value, remaining cost basis, and unrealized gain.

    `price_on(holding, date)` returns a price or None. Holdings with no price
    that day are left out of that point. A date with no priced holding is skipped.
    """
    by_holding = {}
    for txn in txns:
        by_holding.setdefault(txn.holding_id, []).append(txn)
    points = []
    for day in dates:
        value = 0.0
        cost = 0.0
        priced = False
        for holding in holdings:
            snap = position_snapshot(
                by_holding.get(holding.id, []),
                price_on(holding, day),
                day,
                quantity=holding.quantity,
                cost_basis=holding.cost_basis,
            )
            if snap["value"] is None:
                continue
            priced = True
            value += snap["value"]
            cost += snap["cost_basis"]
        if not priced:
            continue
        points.append({
            "date": day.isoformat() if isinstance(day, date) else str(day),
            "value": round(value, 2),
            "cost_basis": round(cost, 2),
            "gain": round(value - cost, 2),
        })
    return points


def chart_lines(points):
    """ECharts lines named Value, Cost basis, and Gain."""
    return [
        {"name": "Value", "points": [{"date": p["date"], "value": p["value"]} for p in points]},
        {"name": "Cost basis", "points": [{"date": p["date"], "value": p["cost_basis"]} for p in points]},
        {"name": "Gain", "points": [{"date": p["date"], "value": p["gain"]} for p in points]},
    ]
