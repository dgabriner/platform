"""Landed cost, supplier comparison, mill math, and workspace pages."""
import re
from datetime import date
from types import SimpleNamespace

import pytest

from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.apps.commodities.models.supplier import Supplier, SupplierQuote
from platform_app.apps.commodities.procurement import mill_versus_flour
from platform_app.apps.commodities.quotes import compare_quote, landed_cost
from platform_app.core.testing import make_row


def test_landed_cost_hand_sample():
    quote = SimpleNamespace(package_qty=50, package_unit="lb", package_price=22.0, freight=4.0, currency="USD")
    landed = landed_cost(quote)
    assert landed["per_target"] == 0.52
    assert "freight" in landed["formula"]


def test_dozen_quote_keeps_dozen_when_pound_conversion_is_refused():
    quote = SimpleNamespace(package_qty=15, package_unit="dozen", package_price=36.0, freight=3.0, currency="USD")
    landed = landed_cost(quote)
    assert landed["per_target"] == pytest.approx(2.6)
    assert landed["target_unit"] == "dozen"
    assert "no documented conversion" in " ".join(landed["assumptions"])


def test_compare_quote_reports_saving_against_benchmark(app, db):
    from platform_app.core.data.observations import upsert_observations
    from platform_app.core.models import Series
    series = Series(source="fake", external_id="BENCH-FLOUR", title="bench", units="USD/lb")
    db.session.add(series)
    db.session.commit()
    upsert_observations(series.id, [(date(2026, 12, 1), 0.60)], commit=True)
    commodity = make_row(Commodity, name="Bench flour", category="grains", unit="lb",
                         series_id=series.id, price_basis="example")
    supplier = make_row(Supplier, name="Mill A")
    quote = make_row(SupplierQuote, supplier_id=supplier.id, commodity_id=commodity.id,
                     quoted_on=date(2026, 12, 1), package_qty=50, package_unit="lb",
                     package_price=22.0, freight=4.0, currency="USD")
    result = compare_quote(quote, commodity)
    assert result["gap_pct"] == -13.33


def test_mill_hand_sample():
    profile = SimpleNamespace(
        flour_lb_month=100, extraction_rate=0.75, throughput_lb_hour=40,
        equipment_cost=8000, equipment_life_lb=200000, kwh_per_flour_lb=0.08,
        labor_hours_per_flour_lb=0.02, labor_rate=22, maintenance_per_flour_lb=0.03,
        transport_per_wheat_lb=0.04, wheat_price_per_lb=0.30, flour_price_per_lb=0.52,
        electricity_price_per_kwh=0.18)
    result = mill_versus_flour(profile)
    # wheat_lb = 100/0.75 = 133.333...
    assert round(result["wheat_lb"], 4) == 133.3333
    assert result["buy_total"] == 52.0
    assert "extraction_rate" in result["formula"]
    assert result["assumptions"]


def test_supplier_pages_are_workspace_scoped(client, login, viewer, member, db, make_workspace):
    other = make_workspace("other-sup")
    mine = make_row(Supplier, name="Mine mill")
    make_row(Supplier, workspace_id=other.id, name="Their mill")
    login(viewer)
    html = client.get("/commodities/suppliers").get_data(as_text=True)
    assert "Mine mill" in html and "Their mill" not in html
    client.post("/logout")
    login(member)
    page = client.get("/commodities/suppliers").get_data(as_text=True)
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    response = client.post("/commodities/quotes", data={
        "csrf_token": csrf, "supplier_id": mine.id, "quoted_on": "2026-12-01", "package_qty": "50",
        "package_unit": "lb", "package_price": "22", "freight": "4", "currency": "USD",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "0.52" in client.get("/commodities/suppliers").get_data(as_text=True)


def test_procurement_page_after_seed(client, login, viewer, db):
    from platform_app.apps.commodities import seed
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/commodities/procurement").get_data(as_text=True)
    assert "data-commodities-procurement" in html
    assert "Mill wheat versus buy flour" in html
    assert "extraction rate" in html
    home = client.get("/commodities/").get_data(as_text=True)
    assert "data-intel-dashboard" in home
    assert "Market in 30 seconds" in home
    suppliers = client.get("/commodities/suppliers").get_data(as_text=True)
    assert "Example Mill Co" in suppliers
    assert "data-row=\"quote\"" in suppliers
    assert "0.52" in suppliers
    assert "0.525" in suppliers
    assert "example" in suppliers


def test_procurement_mill_form_shows_before_a_profile_exists(client, login, member):
    login(member)
    html = client.get("/commodities/procurement").get_data(as_text=True)
    assert "Save mill assumptions" in html
    assert "Mill wheat versus buy flour" in html
