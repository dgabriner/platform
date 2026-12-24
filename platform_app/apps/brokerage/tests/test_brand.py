"""Counterparty brand, theme and Market Book presentation (cp1)."""
import re
from types import SimpleNamespace

import pytest

from platform_app.apps.brokerage import brand, present

HOME = "/brokerage/"
BOOK = "/brokerage/deals"
LOGIN = "/brokerage/login"


@pytest.fixture(autouse=True)
def _fast_hash(app):
    app.config["PASSWORD_HASH_METHOD"] = "pbkdf2:sha256:1"


def _listing(**kw):
    values = dict(quantity_unit="MWh", energy_type="power", price=42.0)
    values.update(kw)
    return SimpleNamespace(**values)


# --- brand configuration ---------------------------------------------------------------------

def test_default_brand(app):
    with app.app_context():
        b = brand.brand()
    assert (b.name, b.descriptor, b.tagline) == ("Counterparty", "Private Markets & Brokerage", "Where markets meet.")


def test_sign_in_page_shows_the_brand(client):
    html = client.get(LOGIN).get_data(as_text=True)
    assert "<title>Sign in · Counterparty</title>" in html
    assert 'class="cp-wordmark">Counterparty<' in html
    assert "Where markets meet." in html
    assert "Anonymous Brokerage" not in html
    assert "It does not execute, clear or settle trades." in html


def test_brand_name_comes_from_settings(app, client, brk):
    app.config.update(BROKERAGE_BRAND_NAME="Basis", BROKERAGE_BRAND_TAGLINE="Markets, organised.")
    html = client.get(LOGIN).get_data(as_text=True)
    assert "<title>Sign in · Basis</title>" in html and "Markets, organised." in html
    assert "Counterparty" not in html
    brk.login(client, brk.member("buyer"))
    page = client.get(HOME).get_data(as_text=True)
    assert 'class="cp-wordmark">Basis<' in page and "Counterparty" not in page


def test_brand_settings_are_trimmed_and_blank_falls_back(app):
    app.config.update(BROKERAGE_BRAND_NAME="  ", BROKERAGE_BRAND_DESCRIPTOR="x" * 200)
    with app.app_context():
        b = brand.brand()
    assert b.name == "Counterparty" and b.descriptor == "x" * 60


def test_layout_keeps_the_brand_link_and_never_inlines_svg(client, brk):
    brk.login(client, brk.member("seller"))
    html = client.get(HOME).get_data(as_text=True)
    assert 'class="brand" href="/brokerage/" data-app="brokerage"' in html
    assert set(re.findall(r'data-app="([^"]*)"', html)) == {"brokerage"}
    assert 'src="/brokerage/static/cp-mark.svg"' in html
    assert "<svg" not in html


# --- theme ---------------------------------------------------------------------------------

@pytest.mark.parametrize("cookie, expected", [("dark", ' data-theme="dark"'), ("light", ' data-theme="light"'),
                                              ("", ""), ("purple", ""), ('"><script>', "")])
def test_theme_cookie_only_takes_known_values(client, cookie, expected):
    client.set_cookie("cp_theme", cookie)
    html = client.get(LOGIN).get_data(as_text=True)
    assert re.search(r"<html lang=\"en\"([^>]*)>", html).group(1) == expected
    assert "<script>" not in html.replace("<script src=", "")


# --- navigation ----------------------------------------------------------------------------

def test_rail_shows_only_what_the_role_can_use(client, brk):
    brk.login(client, brk.member("buyer"))
    html = client.get(BOOK).get_data(as_text=True)
    nav = re.search(r'<nav class="brk-tabs".*?</nav>', html, re.S).group(0)
    assert 'aria-current="page"' in nav and ">Market Book<" in nav
    assert "/brokerage/contacts" not in nav and "/brokerage/manager" not in nav and "/brokerage/sell" not in nav
    assert len(re.findall(r'class="cp-m', nav)) == 5  # at most five tabs on a phone


def test_manager_rail_has_the_desk(client, brk):
    brk.login(client, brk.manager())
    nav = re.search(r'<nav class="brk-tabs".*?</nav>', client.get(HOME).get_data(as_text=True), re.S).group(0)
    assert "The Desk" in nav and "/brokerage/manager" in nav and "/brokerage/contacts" in nav
    assert len(re.findall(r'class="cp-m', nav)) == 5


# --- Market Book presentation ----------------------------------------------------------------

@pytest.mark.parametrize("kw, unit, price", [
    (dict(), "MWh", "$42.00"),
    (dict(quantity_unit="MMBtu", energy_type="natural_gas", price=3.045), "MMBtu", "$3.045"),
    (dict(quantity_unit="MW", energy_type="renewable_ppa", price=45.0), "MWh", "$45.00"),
    (dict(quantity_unit="MW", energy_type="storage", price=10142.0), "MW-month", "$10,142.00"),
    (dict(quantity_unit="MW", energy_type="other", price=3838.0), "MW-month", "$3,838.00"),
    (dict(quantity_unit="MW", energy_type="natural_gas", price=3.0), "MW", "$3.00"),
    (dict(quantity_unit="REC", energy_type="recs", price=24.5), "REC", "$24.50"),
    (dict(quantity_unit="tCO2e", energy_type="carbon", price=None), "tCO2e", ""),
])
def test_unit_price_and_unit(kw, unit, price):
    row = _listing(**kw)
    assert present.price_unit(row) == unit
    assert present.unit_price(row) == price


@pytest.mark.parametrize("months, text", [(None, ""), (12, "12 mo"), (18, "18 mo"), (24, "2 yr"), (120, "10 yr"), (30, "30 mo")])
def test_tenor(months, text):
    assert present.tenor(months) == text


def test_book_rows_show_offer_side_unit_price_and_no_owner(client, brk):
    seller = brk.member("seller", name="Sally Hidden", company="Hidden Co")
    brk.listing(seller, energy_type="renewable_ppa", quantity=150.0, quantity_unit="MW", price=45.0, total_value=None,
                delivery_point="SP15, as generated", term_months=120)
    brk.login(client, brk.member("buyer"))
    html = client.get(BOOK).get_data(as_text=True)
    assert ">Market Book</h1>" in html
    row = re.search(r'<a class="brk-card brk-deal".*?</a>', html, re.S).group(0)
    assert ">Offer<" in row and "$45.00<small>/MWh</small>" in row and "10 yr" in row and "SP15, as generated" in row
    assert "Sally" not in html and "Hidden Co" not in html and seller.handle not in row


def test_book_never_shows_a_price_that_was_not_listed(client, brk):
    seller = brk.member("seller")
    brk.listing(seller, price=None, price_type="negotiable", total_value=None)
    brk.login(client, brk.member("buyer"))
    row = re.search(r'<a class="brk-card brk-deal".*?</a>', client.get(BOOK).get_data(as_text=True), re.S).group(0)
    assert "<small>Negotiable</small>" in row and "$" not in row


def test_sample_rows_carry_a_note(client, brk):
    seller = brk.member("seller")
    brk.listing(seller, is_sample=True)
    brk.login(client, brk.member("buyer"))
    html = client.get(BOOK).get_data(as_text=True)
    assert "Sample data" in html and ">Sample<" in html


def test_instrument_tabs_keep_other_filters(client, brk):
    brk.login(client, brk.member("buyer"))
    html = client.get(BOOK + "?region=PJM&page=2").get_data(as_text=True)
    tabs = re.search(r'<nav class="cp-seg".*?</nav>', html, re.S).group(0)
    assert 'href="/brokerage/deals?region=PJM&amp;energy_type=recs"' in tabs
    assert "page=" not in tabs


def test_detail_price_uses_the_implied_unit(client, brk):
    seller = brk.member("seller")
    deal = brk.listing(seller, energy_type="renewable_ppa", quantity=150.0, quantity_unit="MW", price=45.0)
    brk.login(client, brk.member("buyer"))
    html = client.get(f"/brokerage/deals/{deal.ref}").get_data(as_text=True)
    assert "<dt>Price</dt><dd>$45.00 per MWh</dd>" in html


def test_book_links_keep_only_known_filters(client, brk):
    brk.login(client, brk.member("buyer"))
    r = client.get(BOOK + "?endpoint=x&_external=1&_method=POST&region=PJM&email=a%40b.example&sort=big")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    tabs = re.search(r'<nav class="cp-seg".*?</nav>', html, re.S).group(0)
    assert 'href="/brokerage/deals?region=PJM&amp;sort=big&amp;energy_type=power"' in tabs
    assert "http" not in tabs and "email" not in tabs and "_method" not in tabs


def test_sign_in_copy_states_who_can_see_names(client):
    html = client.get(LOGIN).get_data(as_text=True)
    assert "brokers who keep your number" in html and "desk managers can see who you are" in html
    assert "a manager has to unlock the account" in html


@pytest.mark.parametrize("kw, shown", [
    (dict(quantity_unit="MWh", price_type="fixed", total_value=2100000.0), 2100000.0),
    (dict(quantity_unit="MW", energy_type="renewable_ppa", price_type="fixed", total_value=6750.0), None),
    (dict(quantity_unit="MW", energy_type="storage", price_type="fixed", total_value=850.0), None),
    (dict(quantity_unit="MWh", price_type="index", total_value=500.0), None),
    (dict(quantity_unit="MWh", price_type="fixed", total_value=None), None),
])
def test_notional_only_where_quantity_times_price_is_a_value(kw, shown):
    assert present.notional(_listing(**kw)) == shown


def test_sell_form_does_not_multiply_mw_by_price(app):
    from platform_app.apps.brokerage import listing_form
    from werkzeug.datastructures import MultiDict
    base = {"energy_type": "renewable_ppa", "region": "ERCOT", "quantity": "150", "quantity_unit": "MW",
            "start_date": "2027-01-01", "term_months": "120", "price": "45", "price_type": "fixed", "total_value": ""}
    values, errors = listing_form.parse(MultiDict(base))
    assert errors == {} and values["total_value"] is None
    values, errors = listing_form.parse(MultiDict({**base, "total_value": "60,000,000"}))
    assert errors == {} and values["total_value"] == 60000000.0


def test_mw_listing_in_the_book_has_no_invented_notional(client, brk):
    seller = brk.member("seller")
    brk.listing(seller, quantity=150.0, quantity_unit="MW", energy_type="renewable_ppa", price=45.0,
                price_type="fixed", total_value=6750.0)
    brk.login(client, brk.member("buyer"))
    html = client.get("/brokerage/deals").data.decode()
    assert "$45.00<small>/MWh</small>" in html and "notional" not in html.split('class="cp-book"')[1]


def test_brand_name_can_come_from_the_environment(app, monkeypatch):
    monkeypatch.setenv("BROKERAGE_BRAND_NAME", "Basis")
    app.config.pop("BROKERAGE_BRAND_NAME", None)
    with app.app_context():
        assert brand.brand().name == "Basis"
