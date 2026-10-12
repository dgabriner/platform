"""Hand-checked portfolio performance and thesis stress numbers."""
from datetime import date, timedelta
from types import SimpleNamespace

from platform_app.apps.portfolio.performance import portfolio_points, position_snapshot, snapshot_dates
from platform_app.apps.portfolio.scenario_stress import stress_allocation


def _txn(day, kind, quantity=None, price=None, amount=None, txn_id=1):
    return SimpleNamespace(id=txn_id, date=day, kind=kind, quantity=quantity, price=price, amount=amount,
                           holding_id=1)


def test_buy_then_mark_then_sell_average_cost():
    day = date(2026, 1, 1)
    buy = _txn(day, "buy", 10, 100)
    marked = position_snapshot([buy], 110, day)
    assert marked["value"] == 1100
    assert marked["cost_basis"] == 1000
    assert marked["unrealized"] == 100
    assert marked["realized"] == 0

    sold = position_snapshot([buy, _txn(day, "sell", 4, 120, txn_id=2)], 120, day)
    assert sold["realized"] == 80
    assert sold["cost_basis"] == 600
    assert sold["shares"] == 6
    assert sold["value"] == 720
    assert sold["unrealized"] == 120


def test_gain_identity_includes_dividend_and_fee():
    day = date(2026, 1, 1)
    txns = [
        _txn(day, "buy", 10, 100, txn_id=1),
        _txn(day, "sell", 4, 120, txn_id=2),
        _txn(day, "dividend", amount=5, txn_id=3),
        _txn(day, "fee", amount=2, txn_id=4),
    ]
    snap = position_snapshot(txns, 120, day)
    assert snap["dividends"] == 5 and snap["fees"] == 2
    left = snap["unrealized"] + snap["realized"] + snap["dividends"] - snap["fees"]
    assert left == snap["gain"] == 203


def test_non_finite_price_is_ignored():
    day = date(2026, 1, 1)
    snapped = position_snapshot([_txn(day, "buy", 10, float("nan"))], 110, day)
    assert snapped["shares"] == 0 and snapped["value"] == 0
    marked = position_snapshot([_txn(day, "buy", 10, 100)], float("inf"), day)
    assert marked["shares"] == 10 and marked["value"] is None


def test_oversold_sell_is_capped_and_flagged():
    day = date(2026, 1, 1)
    snap = position_snapshot([
        _txn(day, "buy", 2, 10, txn_id=1),
        _txn(day, "sell", 5, 12, txn_id=2),
    ], 12, day)
    assert snap["oversold"] is True
    assert snap["shares"] == 0
    assert snap["realized"] == 4  # sold the 2 shares at 12 against cost 10


def test_no_ledger_uses_quantity_and_per_share_cost():
    day = date(2026, 1, 1)
    snap = position_snapshot([], 11, day, quantity=10, cost_basis=10)
    assert snap["value"] == 110 and snap["cost_basis"] == 100 and snap["unrealized"] == 10


def test_snapshot_dates_keep_trades_and_cap_the_rest():
    start = date(2026, 1, 1)
    days = [start + timedelta(days=i) for i in range(200)]
    must = {days[0], days[50], days[-1]}
    picked = snapshot_dates(days, must, cap=80)
    assert must <= set(picked)
    assert len(picked) <= 80


def test_chart_gain_is_unrealized_only():
    day = date(2026, 3, 1)
    holding = SimpleNamespace(id=1, quantity=10, cost_basis=50)
    points = portfolio_points([holding], [_txn(day, "buy", 10, 100)], lambda _h, _d: 110, [day])
    assert points == [{"date": "2026-03-01", "value": 1100.0, "cost_basis": 1000.0, "gain": 100.0}]


def _holding(symbol, name, asset_class, thesis, price=100):
    return SimpleNamespace(
        id=1, symbol=symbol, name=name, quantity=1, cost_basis=price, series_id=None,
        target_weight=None, asset_class=asset_class, thesis_label=thesis,
    )


def test_oil_and_rates_shocks_replace_the_heuristic():
    energy = _holding("EN", "Energy", "equity", "oil")
    bond = _holding("BD", "Bond Fund", "bond", "rates")
    cash = _holding("CA", "Cash", "cash", None)
    shocks = [
        SimpleNamespace(factor="oil", change_pct=30, thesis_label="oil_energy"),
        SimpleNamespace(factor="rates", change_pct=1, thesis_label="rates"),
    ]
    scenario = SimpleNamespace(rate_change_pct=0, inflation_pct=0, shocks=shocks)
    out = stress_allocation([energy, bond, cash], scenario)
    by_symbol = {row["holding"].symbol: row for row in out["rows"]}
    assert by_symbol["EN"]["stressed_value"] == 130
    assert by_symbol["BD"]["stressed_value"] == 97
    assert by_symbol["CA"]["stressed_value"] == 100
    assert out["delta"] == 27


def test_oil_tagged_bond_adds_both_shocks():
    holding = _holding("OB", "Bond Fund", "bond", "oil")
    shocks = [
        SimpleNamespace(factor="oil", change_pct=30, thesis_label="oil_energy"),
        SimpleNamespace(factor="rates", change_pct=1, thesis_label="rates"),
    ]
    scenario = SimpleNamespace(rate_change_pct=0, inflation_pct=0)
    out = stress_allocation([holding], scenario, shocks=shocks)
    assert out["rows"][0]["shock_pct"] == 27
    assert out["rows"][0]["stressed_value"] == 127
