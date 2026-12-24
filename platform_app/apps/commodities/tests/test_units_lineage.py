"""Unit conversion, lineage labels, and intelligence math."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from platform_app.apps.commodities.intel import percentile_rank, pct_change, volatility_pct
from platform_app.apps.commodities.lineage import lineage_for
from platform_app.apps.commodities.units import convert_quantity, price_per_unit
from platform_app.core.testing import BAD_NUMBERS


def test_kg_to_lb_uses_documented_factor():
    out = convert_quantity(1, "kg", "lb")
    assert out["quantity"] == pytest.approx(2.2046226218487757)
    price = price_per_unit(1.0, "kg", "lb")
    assert price["price"] == pytest.approx(0.45359237)


def test_dozen_does_not_become_pounds_without_assumption():
    assert convert_quantity(1, "dozen", "lb") is None
    assumed = convert_quantity(1, "dozen", "lb", lb_per_unit=1.5)
    assert assumed["quantity"] == pytest.approx(1.5)


def test_wheat_bushel_uses_standard_weight():
    out = convert_quantity(1, "bushel", "lb", commodity="Example Wheat (fake)")
    assert out["quantity"] == 60.0
    assert convert_quantity(1, "bushel", "lb") is None


@pytest.mark.parametrize("bad", BAD_NUMBERS)
def test_convert_refuses_bad_numbers(bad):
    assert convert_quantity(bad, "lb", "kg") is None


def test_placeholder_lineage_is_not_the_input_price():
    commodity = SimpleNamespace(
        name="Example Lumber (fake)", price_basis=None, currency=None, frequency=None,
        lineage_note=None, series_source="pinksheet", series_key="IRON_ORE")
    series = SimpleNamespace(source="pinksheet", key="pinksheet:IRON_ORE", frequency="Monthly", meta={})
    line = lineage_for(commodity, series, latest_date=date.today())
    assert line["placeholder"].startswith("iron ore")
    assert "the same number" in line["interchange_warning"]


def test_percentile_and_change_hand_sample():
    assert pct_change(10, 12) == 20.0
    assert percentile_rank([1, 2, 3, 4], 4) == 87.5
    start = date(2026, 1, 1)
    points = [(start + timedelta(days=i), 10 + (i % 3)) for i in range(10)]
    assert volatility_pct(points) is not None
