"""Portfolio returns from transactions and stored prices (C5). No network.

Formulas are in README.md ("Returns (C5)"); a hand-checked sample lives in
fixtures/c5_sample/. In short, for one holding or the whole portfolio, over the period from the
first transaction to `as_of`:

* simple return = gain / total bought, where
  gain = market value at as_of + sale proceeds + dividends - total bought - fees;
* time-weighted return (TWR) = product of sub-period factors minus 1. A sub-period ends on each
  transaction date d: factor = (value before d's trades + dividends - fees on d) / value right
  after the previous transaction date's trades. Values use the price on that date;
* money-weighted return = Modified Dietz: gain / sum(w_i * CF_i), where CF_i is +cost of a buy
  or -proceeds of a sale on date t_i and w_i = (as_of - t_i) / (as_of - start) in days.
  Dividends and fees count as gain, not as flows. Not annualized.

Shares never go below zero for data entered since the C5 respin (ledger.py rejects oversells).
Older rows that still sell more than was bought give negative net shares: the row is flagged
(negative_shares) and the page says so, and the return fields are not trustworthy for it.

Price of a holding on date d: the last stored observation of its linked series on or before d;
without one, the last buy or sell price on or before d ("trade"); without that, cost basis.
"""
from bisect import bisect_right
from collections import defaultdict
from datetime import date

from sqlalchemy import and_, or_

from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.models.transaction import Transaction
from platform_app.core.extensions import db
from platform_app.core.models import Observation

QUANTITY_TOLERANCE = 1e-6


class PriceBook:
    """Series closes plus trade prices, looked up as 'last value on or before a date'."""

    def __init__(self, series_points: dict, trades: dict):
        # series_points: series_id -> sorted [(date, value)]; trades: holding_id -> sorted [(date, price)]
        self._series = {k: ([d for d, _ in v], [x for _, x in v]) for k, v in series_points.items()}
        self._trades = {k: ([d for d, _ in v], [x for _, x in v]) for k, v in trades.items()}

    @staticmethod
    def _on_or_before(pair, d):
        if not pair:
            return None
        dates, values = pair
        i = bisect_right(dates, d)
        return values[i - 1] if i else None

    def price(self, holding, d: date):
        """(price, source) with source "series", "trade", "cost_basis" or None."""
        if holding.series_id is not None:
            p = self._on_or_before(self._series.get(holding.series_id), d)
            if p is not None:
                return float(p), "series"
        p = self._on_or_before(self._trades.get(holding.id), d)
        if p is not None:
            return float(p), "trade"
        if holding.cost_basis is not None:
            return float(holding.cost_basis), "cost_basis"
        return None, None


def _first_trade_dates(holdings, txns, as_of: date) -> dict:
    """Earliest transaction on or before as_of, per linked series."""
    series_of = {h.id: h.series_id for h in holdings if h.series_id is not None}
    first = {}
    for t in txns:
        if t.date > as_of:
            continue
        sid = series_of.get(t.holding_id)
        if sid is None:
            continue
        prev = first.get(sid)
        if prev is None or t.date < prev:
            first[sid] = t.date
    return first


def load_price_book(holdings, txns, as_of: date) -> PriceBook:
    """Linked series' observations up to as_of, from each series' first trade, plus trade prices.

    The latest close before that first trade is kept, because price-on-a-date is the last
    observation on or before the date. Older rows are not loaded. A series with no trade on
    or before as_of is still read in full up to as_of.
    """
    ids = sorted({h.series_id for h in holdings if h.series_id is not None})
    points = defaultdict(list)
    if ids:
        first = _first_trade_dates(holdings, txns, as_of)
        window = []
        anchors = []
        for sid in ids:
            start = first.get(sid)
            if start is None:
                window.append(and_(Observation.series_id == sid, Observation.date <= as_of))
            else:
                window.append(and_(
                    Observation.series_id == sid,
                    Observation.date <= as_of,
                    Observation.date >= start,
                ))
                anchors.append((sid, start))
        rows = db.session.execute(
            db.select(Observation.series_id, Observation.date, Observation.value)
            .where(or_(*window))
            .order_by(Observation.series_id, Observation.date)).all()
        for sid, d, v in rows:
            points[sid].append((d, float(v)))
        if anchors:
            anchor_filter = or_(*[
                and_(Observation.series_id == sid, Observation.date < start)
                for sid, start in anchors
            ])
            latest = (
                db.select(
                    Observation.series_id.label("sid"),
                    db.func.max(Observation.date).label("max_date"),
                )
                .where(anchor_filter)
                .group_by(Observation.series_id)
                .subquery()
            )
            for sid, d, v in db.session.execute(
                    db.select(Observation.series_id, Observation.date, Observation.value)
                    .join(latest, and_(
                        Observation.series_id == latest.c.sid,
                        Observation.date == latest.c.max_date,
                    ))).all():
                points[sid].append((d, float(v)))
            for sid in points:
                points[sid].sort(key=lambda pair: pair[0])
    trades = defaultdict(list)
    for t in sorted(txns, key=lambda t: (t.date, t.id or 0)):
        if t.kind in ("buy", "sell"):
            trades[t.holding_id].append((t.date, float(t.price)))
    return PriceBook(points, trades)


def _metrics(holdings, txns, book: PriceBook, as_of: date) -> dict:
    """Simple, time-weighted and Modified Dietz returns for `holdings` taken together."""
    by_id = {h.id: h for h in holdings}
    txns = sorted((t for t in txns if t.holding_id in by_id and t.date <= as_of),
                  key=lambda t: (t.date, t.id or 0))
    shares = defaultdict(float)
    totals = {"bought": 0.0, "proceeds": 0.0, "dividends": 0.0, "fees": 0.0}
    flows = []                     # (date, +buy cost / -sale proceeds)
    by_date = defaultdict(list)
    for t in txns:
        by_date[t.date].append(t)

    def value(d):
        return sum(q * (book.price(by_id[hid], d)[0] or 0.0) for hid, q in shares.items() if q)

    factor, v_after, chained = 1.0, 0.0, False
    for d in sorted(by_date):
        day = by_date[d]
        income = sum(t.cash for t in day if t.kind == "dividend") - sum(t.cash for t in day if t.kind == "fee")
        if v_after > 0:
            factor *= (value(d) + income) / v_after
            chained = True
        for t in day:
            if t.kind == "buy":
                shares[t.holding_id] += float(t.quantity)
                totals["bought"] += t.cash
                flows.append((d, t.cash))
            elif t.kind == "sell":
                shares[t.holding_id] -= float(t.quantity)
                totals["proceeds"] += t.cash
                flows.append((d, -t.cash))
            elif t.kind == "dividend":
                totals["dividends"] += t.cash
            else:
                totals["fees"] += t.cash
        v_after = value(d)
    market_value = value(as_of)
    if v_after > 0:
        factor *= market_value / v_after
        chained = True
    gain = market_value + totals["proceeds"] + totals["dividends"] - totals["bought"] - totals["fees"]
    start = txns[0].date if txns else None
    mwr = None
    if start is not None:
        span = (as_of - start).days
        denom = sum(cf * ((as_of - d).days / span if span else 1.0) for d, cf in flows)
        mwr = gain / denom if denom > 0 else None
    return {
        **totals,
        "shares": {hid: q for hid, q in shares.items()},
        "market_value": market_value,
        "gain": gain,
        "simple": gain / totals["bought"] if totals["bought"] > 0 else None,
        "twr": factor - 1.0 if chained else None,
        "mwr": mwr,
        "start": start,
        "count": len(txns),
    }


def compute_returns(holdings, txns, as_of: date, book: PriceBook | None = None) -> dict:
    """Per-holding rows plus a portfolio total. Holdings without transactions are left out of
    the rows and counted in `without_transactions`."""
    txns = list(txns)
    book = book or load_price_book(holdings, txns, as_of)
    with_tx = {t.holding_id for t in txns if t.date <= as_of}
    rows = []
    for h in holdings:
        if h.id not in with_tx:
            continue
        m = _metrics([h], txns, book, as_of)
        net = m["shares"].get(h.id, 0.0)
        price, source = book.price(h, as_of)
        rows.append({**m, "holding": h, "net_shares": net, "price": price, "price_source": source,
                     "quantity_mismatch": abs(net - float(h.quantity)) > QUANTITY_TOLERANCE,
                     "negative_shares": net < -QUANTITY_TOLERANCE})
    with_rows = [r["holding"] for r in rows]
    total = _metrics(with_rows, txns, book, as_of) if rows else None
    return {"as_of": as_of, "rows": rows, "total": total,
            "without_transactions": sum(1 for h in holdings if h.id not in with_tx),
            "non_series_count": sum(1 for r in rows if r["price_source"] != "series"),
            "negative_count": sum(1 for r in rows if r["negative_shares"])}


def workspace_returns(workspace_id: int, as_of: date | None = None) -> dict:
    """compute_returns for every holding and transaction of one workspace."""
    as_of = as_of or date.today()
    holdings = db.session.execute(
        db.select(Holding).where(Holding.workspace_id == workspace_id)
        .order_by(Holding.symbol).limit(500)).scalars().all()
    txns = db.session.execute(
        db.select(Transaction).where(Transaction.workspace_id == workspace_id,
                                     Transaction.date <= as_of)).scalars().all()
    return compute_returns(holdings, txns, as_of)
