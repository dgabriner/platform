"""C5 returns engine edge cases (pure: no series, prices from trades or a PriceBook)."""
from datetime import date
from types import SimpleNamespace as NS

import pytest

from platform_app.apps.portfolio.models.transaction import Transaction
from platform_app.apps.portfolio.returns import PriceBook, compute_returns, load_price_book
from platform_app.core.data.observations import upsert_observations
from platform_app.core.models import Series


def _h(hid, symbol, qty, series_id=None, cost_basis=None):
    return NS(id=hid, symbol=symbol, quantity=qty, series_id=series_id, cost_basis=cost_basis)


def _t(tid, hid, d, kind, quantity=None, price=None, amount=None):
    return Transaction(id=tid, holding_id=hid, date=date.fromisoformat(d), kind=kind,
                       quantity=quantity, price=price, amount=amount)


def test_single_buy_no_series_uses_trade_price():
    """Without a series the last trade price values the holding: no gain, all returns 0."""
    h = _h(1, "X", 4)
    out = compute_returns([h], [_t(1, 1, "2025-01-01", "buy", 4, 25.0)], date(2025, 6, 30),
                          book=PriceBook({}, {1: [(date(2025, 1, 1), 25.0)]}))
    r = out["rows"][0]
    assert r["price_source"] == "trade" and r["market_value"] == 100.0
    assert r["simple"] == 0.0 and r["twr"] == 0.0 and r["mwr"] == 0.0
    assert out["non_series_count"] == 1


def test_full_sale_then_rebuy_chains_twr_and_skips_empty_period():
    """Buy 1 at 10, sell at 20 (x2), rebuy at 5, end 10 (x2): TWR = 2 x 2 - 1 = 300%.
    The flat period with no shares is skipped. Gain = 20 + 10 - 10 - 5 = 15; simple 15/15 = 100%."""
    h = _h(1, "X", 1, series_id=9)
    book = PriceBook({9: [(date(2025, 1, 1), 10.0), (date(2025, 2, 1), 20.0), (date(2025, 3, 1), 5.0),
                          (date(2025, 4, 1), 10.0)]}, {})
    txns = [_t(1, 1, "2025-01-01", "buy", 1, 10.0), _t(2, 1, "2025-02-01", "sell", 1, 20.0),
            _t(3, 1, "2025-03-01", "buy", 1, 5.0)]
    r = compute_returns([h], txns, date(2025, 4, 1), book=book)["rows"][0]
    assert r["twr"] == pytest.approx(3.0)
    assert r["gain"] == pytest.approx(15.0) and r["simple"] == pytest.approx(1.0)


def test_holdings_without_transactions_are_counted_not_rowed():
    a, b = _h(1, "A", 2), _h(2, "B", 3)
    out = compute_returns([a, b], [_t(1, 1, "2025-01-01", "buy", 2, 10.0)], date(2025, 1, 31),
                          book=PriceBook({}, {1: [(date(2025, 1, 1), 10.0)]}))
    assert [r["holding"].symbol for r in out["rows"]] == ["A"]
    assert out["without_transactions"] == 1


def test_quantity_mismatch_is_flagged():
    h = _h(1, "X", 7)   # holding says 7, transactions say 2
    r = compute_returns([h], [_t(1, 1, "2025-01-01", "buy", 2, 10.0)], date(2025, 1, 2),
                        book=PriceBook({}, {1: [(date(2025, 1, 1), 10.0)]}))["rows"][0]
    assert r["net_shares"] == 2.0 and r["quantity_mismatch"] is True


def test_transactions_after_as_of_are_ignored():
    h = _h(1, "X", 1, series_id=9)
    book = PriceBook({9: [(date(2025, 1, 1), 10.0), (date(2025, 6, 1), 12.0)]}, {})
    txns = [_t(1, 1, "2025-01-01", "buy", 1, 10.0), _t(2, 1, "2025-07-01", "buy", 100, 12.0)]
    r = compute_returns([h], txns, date(2025, 6, 1), book=book)["rows"][0]
    assert r["bought"] == 10.0 and r["count"] == 1 and r["twr"] == pytest.approx(0.2)


def test_empty_portfolio():
    out = compute_returns([], [], date(2025, 1, 1), book=PriceBook({}, {}))
    assert out["rows"] == [] and out["total"] is None


def test_twr_values_flow_dates_at_close_not_trade_price():
    """Buy 10 at a trade price of 100 while the stored close is 110, and the close is still
    110 on as_of. Simple return uses the trade cash (10%). TWR marks the buy date at the close,
    so it stays 0. Marking the flow date at the trade price would make TWR 10%."""
    h = _h(1, "X", 10, series_id=9)
    book = PriceBook(
        {9: [(date(2025, 1, 2), 110.0), (date(2025, 1, 3), 110.0)]},
        {1: [(date(2025, 1, 2), 100.0)]},
    )
    txns = [_t(1, 1, "2025-01-02", "buy", 10, 100.0)]
    r = compute_returns([h], txns, date(2025, 1, 3), book=book)["rows"][0]
    assert r["price_source"] == "series" and r["price"] == 110.0
    assert r["bought"] == 1000.0 and r["market_value"] == 1100.0
    assert r["simple"] == pytest.approx(0.1)
    assert r["twr"] == pytest.approx(0.0)


def test_load_price_book_bounds_observations_at_first_trade(app, db):
    """Each series is read from its first trade through as_of, plus the latest close before
    that trade. Older rows are not loaded. The pre-trade close still prices the trade date,
    so a trade price that differs from the close does not replace the series."""
    def add_series(ext, points):
        s = Series(source="fake", external_id=ext, title=ext, units="USD", frequency="daily")
        db.session.add(s)
        db.session.flush()
        upsert_observations(s.id, points, commit=False)
        return s

    early = date(2010, 1, 1)
    series_a = add_series("PF-BOUND-A", [(early, 1.0), (date(2020, 6, 1), 20.0)])
    series_b = add_series("PF-BOUND-B", [
        (early, 1.0), (date(2023, 5, 1), 50.0), (date(2024, 8, 1), 80.0)])
    db.session.commit()
    holding_a = NS(id=1, series_id=series_a.id, symbol="A", quantity=1, cost_basis=None)
    holding_b = NS(id=2, series_id=series_b.id, symbol="B", quantity=1, cost_basis=None)
    txns = [
        NS(id=1, holding_id=1, date=date(2020, 1, 15), kind="buy", price=9.0),
        NS(id=2, holding_id=2, date=date(2024, 6, 1), kind="buy", price=10.0),
    ]
    book = load_price_book([holding_a, holding_b], txns, date(2024, 8, 15))
    assert book.price(holding_a, date(2020, 1, 15)) == (1.0, "series")
    assert book.price(holding_b, date(2024, 6, 1)) == (50.0, "series")
    assert book.price(holding_b, date(2024, 8, 15)) == (80.0, "series")
    assert early in book._series[series_a.id][0]
    assert date(2020, 6, 1) in book._series[series_a.id][0]
    assert date(2023, 5, 1) in book._series[series_b.id][0]
    assert early not in book._series[series_b.id][0]
