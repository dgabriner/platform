"""Rebalance suggestions normalize the targets so buys and sells net to zero, the allocation view
warns when targets do not add up to 100%, and cost-basis priced rows are labeled (no network)."""
from datetime import date
from types import SimpleNamespace

import pytest

from platform_app.apps.portfolio.allocation import COST_BASIS_NO_DATA, COST_BASIS_NO_SERIES, holding_allocation
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.core.data.observations import upsert_observations
from platform_app.core.testing import make_row


def _h(symbol, qty, cost, target=None, series_id=None):
    """A holding priced at cost basis (no series), so these tests need no database."""
    return SimpleNamespace(symbol=symbol, quantity=qty, cost_basis=cost, target_weight=target,
                           series_id=series_id, id=None)


def _by_symbol(result):
    return {r["holding"].symbol: r for r in result["rows"]}


def test_targets_adding_to_100_are_used_as_is():
    result = holding_allocation([_h("A", 10, 100, 60), _h("B", 10, 100, 40)])   # 1000 + 1000
    rows = _by_symbol(result)
    assert result["targets_ok"] is True and result["normalized"] is False
    assert rows["A"]["normalized_target"] == 60 and rows["A"]["suggestion"] == 200.0
    assert rows["B"]["suggestion"] == -200.0
    assert result["net_suggestion"] == 0.0


@pytest.mark.parametrize("targets", [(50, 30), (90, 60), (10, 10)])
def test_targets_not_adding_to_100_are_normalized_and_net_to_zero(targets):
    ta, tb = targets
    result = holding_allocation([_h("A", 10, 100, ta), _h("B", 30, 100, tb)])   # 1000 + 3000
    rows = _by_symbol(result)
    assert result["targets_ok"] is False and result["normalized"] is True
    assert result["target_sum"] == ta + tb
    share_a = ta / (ta + tb)
    assert rows["A"]["normalized_target"] == pytest.approx(share_a * 100, abs=0.01)
    assert rows["A"]["suggestion"] == pytest.approx(4000 * share_a - 1000, abs=0.01)
    assert rows["A"]["suggestion"] + rows["B"]["suggestion"] == 0
    assert result["net_suggestion"] == 0.0


def test_rounding_leftovers_still_net_to_zero_to_the_cent():
    holdings = [_h("A", 1, 100, 1), _h("B", 1, 0.01, 1), _h("C", 1, 33.33, 1)]   # thirds of 133.34
    result = holding_allocation(holdings)
    cents = [round(r["suggestion"] * 100) for r in result["rows"]]
    assert sum(cents) == 0 and result["net_suggestion"] == 0.0


def test_holdings_without_target_are_left_alone():
    result = holding_allocation([_h("A", 10, 100, 25), _h("B", 10, 100, 25), _h("KEEP", 50, 100)])
    rows = _by_symbol(result)
    assert rows["KEEP"]["suggestion"] is None and rows["KEEP"]["normalized_target"] is None
    assert result["rebalance_pool_value"] == 2000.0   # only A and B take part
    assert rows["A"]["suggestion"] == 0.0 and rows["B"]["suggestion"] == 0.0
    assert result["targets_ok"] is False   # 50% entered


def test_target_without_any_price_is_counted_and_left_out():
    result = holding_allocation([_h("A", 10, 100, 50), _h("NOPRICE", 10, None, 50)])
    rows = _by_symbol(result)
    assert rows["NOPRICE"]["value"] is None and rows["NOPRICE"]["suggestion"] is None
    assert result["targets_without_value"] == 1
    assert rows["A"]["normalized_target"] == 100.0 and rows["A"]["suggestion"] == 0.0


def test_all_zero_targets_give_no_suggestions():
    result = holding_allocation([_h("A", 10, 100, 0), _h("B", 10, 100, 0)])
    assert all(r["suggestion"] is None for r in result["rows"])
    assert result["targets_ok"] is False and result["rebalance_applied"] is False
    assert result["net_suggestion"] is None


def test_no_targets_means_no_warning():
    result = holding_allocation([_h("A", 10, 100)])
    assert result["targets_ok"] is None and result["net_suggestion"] is None


def test_cost_basis_rows_are_labeled_and_their_share_reported(app, db):
    from platform_app.core.models import Series
    priced = Series(source="fake", external_id="PRICED-T", title="priced")
    empty = Series(source="fake", external_id="EMPTY-T", title="no data")
    db.session.add_all([priced, empty])
    db.session.commit()
    upsert_observations(priced.id, [(date(2026, 1, 2), 30.0)])
    a = make_row(Holding, symbol="LIVE", quantity=10, cost_basis=5, series_id=priced.id)      # 300 at market
    b = make_row(Holding, symbol="NOSERIES", quantity=10, cost_basis=10)                      # 100 at cost
    c = make_row(Holding, symbol="NODATA", quantity=10, cost_basis=10, series_id=empty.id)    # 100 at cost
    result = holding_allocation([a, b, c])
    rows = _by_symbol(result)
    assert rows["LIVE"]["price_source"] == "series" and rows["LIVE"]["price"] == 30.0
    assert rows["LIVE"]["price_note"] is None
    assert rows["NOSERIES"]["price_source"] == "cost_basis" and rows["NOSERIES"]["price_note"] == COST_BASIS_NO_SERIES
    assert rows["NODATA"]["price_source"] == "cost_basis" and rows["NODATA"]["price_note"] == COST_BASIS_NO_DATA
    assert result["total"] == 500.0
    assert result["cost_basis_value"] == 200.0 and result["cost_basis_pct"] == 40.0
    assert result["cost_basis_count"] == 2


def _page(client, login, viewer):
    login(viewer)
    return client.get("/portfolio/").data.decode()


def test_page_warns_when_targets_do_not_add_to_100(client, login, viewer, app, db):
    make_row(Holding, symbol="W-A", quantity=10, cost_basis=100, target_weight=50)
    make_row(Holding, symbol="W-B", quantity=10, cost_basis=100, target_weight=20)
    html = _page(client, login, viewer)
    assert "data-target-warning" in html and "add up to 70.00%, not 100%" in html
    assert "data-rebalance-note" in html and "normalizes the targets to 100%" in html
    assert "net to zero" in html


def test_page_says_targets_are_normalized_only_across_holdings_with_a_target(client, login, viewer, app, db):
    make_row(Holding, symbol="T-A", quantity=10, cost_basis=100, target_weight=40)
    make_row(Holding, symbol="T-B", quantity=10, cost_basis=100, target_weight=40)
    make_row(Holding, symbol="NO-T", quantity=10, cost_basis=100)           # no target
    html = " ".join(_page(client, login, viewer).split())
    assert "but only across the holdings that have a target; holdings without a target are not counted" in html
    assert "normalizes the targets to 100% only across the holdings that have a target" in html
    assert 'title="Targets scaled to 100% across holdings that have a target only">Normalized %' in html


def test_page_has_no_warning_when_targets_add_to_100(client, login, viewer, app, db):
    make_row(Holding, symbol="OK-A", quantity=10, cost_basis=100, target_weight=70)
    make_row(Holding, symbol="OK-B", quantity=10, cost_basis=100, target_weight=30)
    html = _page(client, login, viewer)
    assert "data-target-warning" not in html
    assert "data-rebalance-note" in html


def test_page_labels_cost_basis_rows_and_share(client, login, viewer, app, db):
    from platform_app.core.data.fake_seed import ensure_fake_series, fake_series_by_key
    ensure_fake_series(commit=True)
    make_row(Holding, symbol="MARKET-T", quantity=1, cost_basis=1,
             series_id=fake_series_by_key()["FAKE-SPY-DEMO"].id)
    make_row(Holding, symbol="COST-T", quantity=1, cost_basis=50)
    html = _page(client, login, viewer)
    assert html.count("data-cost-basis-badge") == 1 and COST_BASIS_NO_SERIES in html
    assert 'data-price-source="cost_basis"' in html and 'data-price-source="series"' in html
    assert "data-cost-basis-share" in html and "is priced at cost basis" in html


def test_page_has_no_cost_basis_note_when_all_priced(client, login, viewer, app, db):
    from platform_app.apps.portfolio import seed
    from platform_app.core.data.fake_seed import ensure_fake_series
    ensure_fake_series(commit=True)
    seed()
    db.session.commit()
    html = _page(client, login, viewer)
    assert "data-cost-basis-badge" not in html and "data-cost-basis-share" not in html
    assert "data-target-warning" not in html   # seed targets are 60/30/10
