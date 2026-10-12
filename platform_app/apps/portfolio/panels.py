"""Home-page performance, allocation groups, and the snapshot export rows."""
from datetime import date
from types import SimpleNamespace

from platform_app.apps.portfolio.allocation import allocation_groups
from platform_app.apps.portfolio.models.transaction import Transaction
from platform_app.apps.portfolio.performance import (
    chart_lines, portfolio_points, position_snapshot, snapshot_dates,
)
from platform_app.apps.portfolio.returns import load_price_book
from platform_app.core.extensions import db
from platform_app.core.ui.chartjson import chart_json

SNAPSHOT_COLUMNS = (
    "symbol", "name", "asset_class", "thesis_label", "quantity", "price",
    "market_value", "cost_basis", "unrealized_gain", "realized_gain", "dividends", "fees",
)


def _fixture(holdings) -> bool:
    """True when a name is marked fake or a linked series source is fake."""
    for holding in holdings:
        blob = f"{holding.name or ''} {holding.symbol or ''}"
        if "(fake)" in blob.lower():
            return True
    ids = [h.series_id for h in holdings if h.series_id]
    if not ids:
        return False
    from platform_app.core.models import Series
    sources = db.session.execute(
        db.select(Series.source).where(Series.id.in_(ids))).scalars()
    return any((source or "").lower() == "fake" for source in sources)


def _totals(snaps):
    unrealized = realized = dividends = fees = value = cost = 0.0
    for snap in snaps:
        if snap["unrealized"] is not None:
            unrealized += snap["unrealized"]
        if snap["value"] is not None:
            value += snap["value"]
        cost += snap["cost_basis"]
        realized += snap["realized"]
        dividends += snap["dividends"]
        fees += snap["fees"]
    return {
        "unrealized": round(unrealized, 2),
        "realized": round(realized, 2),
        "dividends": round(dividends, 2),
        "fees": round(fees, 2),
        "value": round(value, 2),
        "cost_basis": round(cost, 2),
    }


def assemble(holdings, allocation, *, as_of=None):
    """Chart JSON, group pies, gain split, and fixture flag for the home page."""
    as_of = as_of or date.today()
    txns = []
    if holdings:
        txns = db.session.execute(
            Transaction.scoped().where(Transaction.holding_id.in_([h.id for h in holdings]))
            .order_by(Transaction.date, Transaction.id)).scalars().all()
    book = load_price_book(holdings, txns, as_of)
    must = {t.date for t in txns if t.date <= as_of} | {as_of}
    dates = snapshot_dates(_candidate_dates(holdings, as_of) | must, must)
    points = portfolio_points(holdings, txns, lambda h, d: book.price(h, d)[0], dates)
    snaps = _snaps(holdings, txns, book, as_of)
    return {
        "chart_json": chart_json(chart_lines(points)),
        "by_class": allocation_groups(allocation["rows"], "asset_class"),
        "by_thesis": allocation_groups(allocation["rows"], "thesis_label"),
        "snapshot": _totals(snaps),
        "fixture": _fixture(holdings),
        "as_of": as_of.isoformat(),
    }


def snapshot_rows(holdings, *, as_of=None):
    """SimpleNamespace rows for the snapshot CSV. Workspace scope is the caller's query."""
    as_of = as_of or date.today()
    ids = [h.id for h in holdings]
    txns = []
    if ids:
        txns = db.session.execute(
            Transaction.scoped().where(Transaction.holding_id.in_(ids))
            .order_by(Transaction.date, Transaction.id)).scalars().all()
    book = load_price_book(holdings, txns, as_of)
    rows = []
    for holding, snap in zip(holdings, _snaps(holdings, txns, book, as_of)):
        rows.append(SimpleNamespace(
            symbol=holding.symbol,
            name=holding.name,
            asset_class=holding.asset_class,
            thesis_label=holding.thesis_label,
            quantity=snap["shares"],
            price=snap["price"],
            market_value=None if snap["value"] is None else round(snap["value"], 2),
            cost_basis=round(snap["cost_basis"], 2),
            unrealized_gain=None if snap["unrealized"] is None else round(snap["unrealized"], 2),
            realized_gain=round(snap["realized"], 2),
            dividends=round(snap["dividends"], 2),
            fees=round(snap["fees"], 2),
        ))
    return rows


def _snaps(holdings, txns, book, as_of):
    by_holding = {}
    for txn in txns:
        by_holding.setdefault(txn.holding_id, []).append(txn)
    snaps = []
    for holding in holdings:
        price, _source = book.price(holding, as_of)
        snaps.append(position_snapshot(
            by_holding.get(holding.id, []),
            price,
            as_of,
            quantity=holding.quantity,
            cost_basis=holding.cost_basis,
        ))
    return snaps


def _candidate_dates(holdings, as_of):
    from platform_app.core.models import Observation
    ids = [h.series_id for h in holdings if h.series_id]
    if not ids:
        return set()
    rows = db.session.execute(
        db.select(Observation.date).where(
            Observation.series_id.in_(ids), Observation.date <= as_of).distinct()).scalars()
    return set(rows)
