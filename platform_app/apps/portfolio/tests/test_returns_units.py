"""C5 returns engine edge cases (pure: no series, prices from trades or a PriceBook)."""
from datetime import date
from types import SimpleNamespace as NS

import pytest

from platform_app.apps.portfolio.models.transaction import Transaction
from platform_app.apps.portfolio.returns import PriceBook, compute_returns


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
