"""Sell slice: the listing form parser, posting a deal, editing, status changes, My listings."""
import datetime as dt
import math
import re

import pytest

from platform_app.apps.brokerage import access, listing_form
from platform_app.apps.brokerage.constants import DETAILS_MAX
from platform_app.apps.brokerage.models.listing import Listing
from platform_app.apps.brokerage.models.member import Member
from platform_app.core.extensions import db

GOOD = {
    "energy_type": "power", "region": "ERCOT", "state": "tx", "delivery_point": "Houston Hub",
    "quantity": "50,000", "quantity_unit": "MWh", "shape": "baseload", "start_date": "2027-01-01",
    "term_months": "24", "price": "42.50", "price_type": "fixed", "total_value": "", "details": "Firm. Net 30.",
}
REQUIRED_ONLY = {"energy_type": "natural_gas", "region": "PJM", "quantity": "1000", "quantity_unit": "MMBtu",
                 "start_date": "2027-06-01", "term_months": "12"}
REF_RE = re.compile(r"D-[23456789A-HJ-NP-Z]{5}")
INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>")


def form(**kw):
    data = dict(GOOD)
    data.update(kw)
    return data


def count_listings():
    return db.session.execute(db.select(db.func.count()).select_from(Listing)).scalar()


def assert_clean_page(html):
    assert not INLINE_SCRIPT.search(html), "inline script"
    assert not re.search(r"\son[a-z]+=", html), "inline event handler"
    assert "\u2013" not in html and "\u2014" not in html, "en or em dash"


# --- listing_form.parse -----------------------------------------------------------------------
def test_parse_good_form(app):
    values, errors = listing_form.parse(GOOD)
    assert errors == {}
    assert values == {
        "energy_type": "power", "region": "ERCOT", "state": "TX", "delivery_point": "Houston Hub",
        "quantity": 50000.0, "quantity_unit": "MWh", "shape": "baseload", "start_date": dt.date(2027, 1, 1),
        "term_months": 24, "price": 42.5, "price_type": "fixed", "total_value": 2125000.0,
        "details": "Firm. Net 30.",
    }
    assert set(values) == set(listing_form.FIELDS)


def test_parse_required_only_uses_defaults(app):
    values, errors = listing_form.parse(REQUIRED_ONLY)
    assert errors == {}
    assert values["price_type"] == "negotiable" and values["shape"] == ""
    assert values["state"] is None and values["delivery_point"] is None and values["details"] is None
    assert values["price"] is None and values["total_value"] is None
    assert values["term_months"] == 12 and isinstance(values["term_months"], int)


def test_parse_empty_form_reports_every_required_field(app):
    values, errors = listing_form.parse({})
    assert set(errors) == {"energy_type", "region", "quantity", "quantity_unit", "start_date", "term_months"}
    assert values["price_type"] == "negotiable"


def test_parse_strips_spaces_and_tolerates_non_text(app):
    values, errors = listing_form.parse(form(region="  CAISO ", quantity=" 7 ", details=None, state=" ca "))
    assert errors == {} and values["region"] == "CAISO" and values["quantity"] == 7.0 and values["state"] == "CA"
    assert values["details"] is None


@pytest.mark.parametrize("field, raw, words", [
    ("energy_type", "", "energy type"), ("energy_type", "coal", "energy type"),
    ("region", "", "region"), ("region", "MARS", "region"), ("region", "caiso", "region"),
    ("quantity_unit", "", "unit"), ("quantity_unit", "kWh", "unit"),
    ("shape", "triangle", "shape"), ("price_type", "barter", "price type"),
    ("state", "Texas", "2 letters"), ("state", "T1", "2 letters"), ("state", "X", "2 letters"),
    ("delivery_point", "x" * 81, "80 characters"),
    ("quantity", "", "Enter a quantity"), ("quantity", "abc", "Enter a number"),
    ("quantity", "nan", "Enter a number"), ("quantity", "NaN", "Enter a number"), ("quantity", "inf", "Enter a number"),
    ("quantity", "-inf", "Enter a number"), ("quantity", "Infinity", "Enter a number"),
    ("quantity", "1e400", "Enter a number"), ("quantity", "1,5", "Enter a number"),
    ("quantity", "50.000,00", "Enter a number"), ("quantity", "5,0000", "Enter a number"),
    ("quantity", "$500", "Enter a number"), ("quantity", "1_000", "Enter a number"),
    ("quantity", "-5", "more than 0"), ("quantity", "0", "more than 0"), ("quantity", "-0", "more than 0"),
    ("quantity", "1000000001", "Too big"), ("quantity", "1e10", "Too big"),
    ("start_date", "", "Pick a start date"), ("start_date", "2027-13-01", "real date"),
    ("start_date", "2027-02-30", "real date"), ("start_date", "01/02/2027", "real date"),
    ("start_date", "20270101", "real date"), ("start_date", "2027-W01-1", "real date"),
    ("start_date", "2027-1-1", "real date"), ("start_date", "1999-12-31", "2000 to 2100"),
    ("start_date", "2101-01-01", "2000 to 2100"),
    ("term_months", "", "term in months"), ("term_months", "0", "1 to 360"), ("term_months", "361", "1 to 360"),
    ("term_months", "1.5", "1 to 360"), ("term_months", "nan", "1 to 360"), ("term_months", "twelve", "1 to 360"),
    ("term_months", "-3", "1 to 360"), ("term_months", "1e2", "1 to 360"),
    ("price", "-1", "negative"), ("price", "-0.01", "negative"), ("price", "nan", "Enter a number"),
    ("price", "inf", "Enter a number"), ("price", "1e400", "Enter a number"), ("price", "abc", "Enter a number"),
    ("price", "10000000.01", "Too big"),
    ("total_value", "-1", "negative"), ("total_value", "nan", "Enter a number"),
    ("total_value", "1e400", "Enter a number"), ("total_value", "100000000001", "Too big"),
    ("details", "x" * (DETAILS_MAX + 1), "characters at most"),
])
def test_parse_refuses(app, field, raw, words):
    values, errors = listing_form.parse(form(**{field: raw}))
    assert set(errors) == {field}, errors
    assert words in errors[field]
    assert len(errors[field]) < 200


@pytest.mark.parametrize("field, raw", [
    ("details", "Call me at 415-555-0123"), ("details", "Email me@example.com"),
    ("details", "Ring (212) 555 0199 after 5"), ("details", "+44 20 7946 0958"),
    ("delivery_point", "ask@seller.example.com"), ("delivery_point", "4155550123"),
])
def test_parse_refuses_contact_info_in_text_others_see(app, field, raw):
    values, errors = listing_form.parse(form(**{field: raw}))
    assert errors == {field: access.CONTACT_INFO_ERROR}


@pytest.mark.parametrize("field, raw, want", [
    ("quantity", "1000000000", 1e9), ("quantity", "0.001", 0.001), ("quantity", "1,250,000.5", 1250000.5),
    ("quantity", "50,000", 50000.0), ("quantity", "+12", 12.0),
    ("start_date", "2000-01-01", dt.date(2000, 1, 1)), ("start_date", "2100-12-31", dt.date(2100, 12, 31)),
    ("term_months", "1", 1), ("term_months", "360", 360),
    ("price", "0", 0.0), ("price", "10000000", 1e7), ("price", "$1,250.75", 1250.75), ("price", "$ 3", 3.0),
    ("total_value", "100000000000", 1e11), ("total_value", "$2,100,000", 2100000.0), ("total_value", "0", 0.0),
    ("details", "x" * DETAILS_MAX, "x" * DETAILS_MAX), ("details", "50,000 MWh at SP15, start 2027-01-01", None),
    ("state", "ny", "NY"), ("delivery_point", "x" * 80, "x" * 80),
])
def test_parse_accepts_limits(app, field, raw, want):
    values, errors = listing_form.parse(form(**{"total_value": "1", field: raw}))  # typed total: no product cap
    assert errors == {}, errors
    assert values[field] == (raw if want is None else want)


def test_parse_negative_zero_price_is_plain_zero(app):
    values, errors = listing_form.parse(form(price="-0"))
    assert errors == {} and values["price"] == 0.0 and math.copysign(1, values["price"]) == 1


def test_parse_blank_price_type_means_negotiable(app):
    values, errors = listing_form.parse(form(price_type=""))
    assert errors == {} and values["price_type"] == "negotiable"


def test_total_value_computed_from_quantity_and_price(app):
    values, errors = listing_form.parse(form(quantity="7", price="1.234", total_value=""))
    assert errors == {} and values["total_value"] == 8.64


def test_total_value_typed_wins(app):
    values, errors = listing_form.parse(form(quantity="7", price="1.234", total_value="999"))
    assert errors == {} and values["total_value"] == 999.0


def test_total_value_not_computed_without_price_or_with_bad_numbers(app):
    assert listing_form.parse(form(price=""))[0]["total_value"] is None
    values, errors = listing_form.parse(form(price="abc"))
    assert set(errors) == {"price"} and values["total_value"] is None
    values, errors = listing_form.parse(form(quantity="abc"))
    assert set(errors) == {"quantity"} and values["total_value"] is None


def test_total_value_computed_too_big_is_refused(app):
    values, errors = listing_form.parse(form(quantity="1000000000", price="10000000", total_value=""))
    assert set(errors) == {"total_value"} and "too big" in errors["total_value"]


def test_parse_keeps_typed_text_for_bad_fields(app):
    values, errors = listing_form.parse(form(quantity="lots", start_date="soon", term_months="x"))
    assert values["quantity"] == "lots" and values["start_date"] == "soon" and values["term_months"] == "x"
    text = listing_form.as_text(values)
    assert text["quantity"] == "lots" and text["price"] == "42.5" and text["state"] == "TX"


def test_as_text_formats_numbers_and_dates(app):
    text = listing_form.as_text({"quantity": 50000.0, "price": 1e-05, "total_value": 1e16,
                                 "start_date": dt.date(2027, 2, 1), "term_months": 6, "details": None})
    assert text["quantity"] == "50000" and text["price"] == "0.00001" and text["total_value"] == "10000000000000000"
    assert text["start_date"] == "2027-02-01" and text["term_months"] == "6" and text["details"] == ""
    assert set(text) == set(listing_form.FIELDS)


def test_initial_defaults_and_edit_values(app, brk):
    new = listing_form.initial()
    assert new["quantity_unit"] == "MWh" and new["price_type"] == "negotiable" and new["quantity"] == ""
    seller = brk.member("seller")
    computed = brk.listing(seller, quantity=1000.0, price=50.0, total_value=50000.0)
    text = listing_form.initial(computed)
    assert text["total_value"] == "" and text["quantity"] == "1000" and text["price"] == "50"
    assert text["start_date"] == "2027-01-01"
    custom = brk.listing(seller, quantity=1000.0, price=50.0, total_value=48000.0)
    assert listing_form.initial(custom)["total_value"] == "48000"


# --- posting a deal ---------------------------------------------------------------------------------
def test_new_form_page(client, brk):
    seller = brk.member("seller")
    brk.login(client, seller)
    r = client.get("/brokerage/sell/new")
    html = r.data.decode()
    assert r.status_code == 200
    assert "Do not put names, phone numbers or emails here." in html
    assert f"Buyers see your deal as {seller.public_label}." in html
    assert 'name="quantity"' in html and 'inputmode="decimal"' in html and 'type="date"' in html
    assert 'action="/brokerage/sell/new"' in html and 'name="csrf_token"' in html
    assert_clean_page(html)


@pytest.mark.parametrize("role", ["seller", "broker"])
def test_post_a_deal(client, brk, role):
    owner = brk.member(role)
    brk.login(client, owner)
    r = client.post("/brokerage/sell/new", data=GOOD)
    assert r.status_code == 302
    listing = db.session.execute(db.select(Listing)).scalar_one()
    assert r.headers["Location"].endswith(f"/brokerage/deals/{listing.ref}")
    assert REF_RE.fullmatch(listing.ref)
    assert listing.owner_id == owner.id and listing.workspace_id == access.workspace_id()
    assert listing.status == "active" and listing.is_sample is False
    assert listing.quantity == 50000.0 and listing.state == "TX" and listing.total_value == 2125000.0
    assert listing.start_date == dt.date(2027, 1, 1) and listing.term_months == 24
    page = client.get(r.headers["Location"]).data.decode()
    assert f"Your deal {listing.ref} is live" in page


def test_post_errors_rerender_with_values_and_create_nothing(client, brk):
    seller = brk.member("seller")
    brk.login(client, seller)
    r = client.post("/brokerage/sell/new", data=form(quantity="lots", details="mail me@example.com", region=""))
    html = r.data.decode()
    assert r.status_code == 400 and count_listings() == 0
    assert 'value="lots"' in html and "Enter a number, like 50,000." in html
    assert access.CONTACT_INFO_ERROR in html and "Pick a region." in html
    assert "Check the marked fields." in html
    assert 'value="Houston Hub"' in html and 'value="TX"' in html  # good fields are kept too
    assert html.count("has-error") == 3
    assert_clean_page(html)


def test_post_escapes_text(client, brk):
    seller = brk.member("seller")
    brk.login(client, seller)
    r = client.post("/brokerage/sell/new", data=form(quantity="<b>x</b>", details="<script>alert(1)</script>"))
    html = r.data.decode()
    assert r.status_code == 400 and "<script>alert" not in html and "&lt;script&gt;" in html
    assert "<b>x</b>" not in html


def test_buyer_gets_403_on_every_sell_page(client, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    listing = brk.listing(seller)
    brk.login(client, buyer)
    assert client.get("/brokerage/sell").status_code == 403
    assert client.get("/brokerage/sell/new").status_code == 403
    assert client.post("/brokerage/sell/new", data=GOOD).status_code == 403
    assert client.get(f"/brokerage/sell/{listing.ref}/edit").status_code == 403
    assert client.post(f"/brokerage/sell/{listing.ref}/edit", data=GOOD).status_code == 403
    assert client.post(f"/brokerage/sell/{listing.ref}/status", data={"status": "closed"}).status_code == 403
    assert count_listings() == 1 and listing.status == "active" and listing.quantity == 1000.0


@pytest.mark.parametrize("method, path", [
    ("get", "/brokerage/sell"), ("get", "/brokerage/sell/new"), ("post", "/brokerage/sell/new"),
    ("get", "/brokerage/sell/D-AAAAA/edit"), ("post", "/brokerage/sell/D-AAAAA/status"),
])
def test_signed_out_goes_to_brokerage_login(client, method, path):
    r = getattr(client, method)(path)
    assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"]


# --- my listings -----------------------------------------------------------------------------------
def test_my_listings_every_status_newest_first_with_room_counts(client, brk):
    seller, other = brk.member("seller"), brk.member("seller")
    b1, b2, b3 = brk.member("buyer"), brk.member("buyer"), brk.member("buyer")
    base = dt.datetime(2026, 12, 1, 12, 0)
    old = brk.listing(seller, status="withdrawn", created_at=base)
    mid = brk.listing(seller, status="paused", created_at=base + dt.timedelta(days=1))
    new = brk.listing(seller, status="active", created_at=base + dt.timedelta(days=2))
    theirs = brk.listing(other, created_at=base + dt.timedelta(days=3))
    brk.room(new, b1)
    brk.room(new, b2)
    brk.room(mid, b3)
    brk.room(theirs, b1)
    brk.login(client, seller)
    r = client.get("/brokerage/sell")
    html = r.data.decode()
    assert r.status_code == 200
    assert theirs.ref not in html
    positions = [html.index(x.ref) for x in (new, mid, old)]
    assert positions == sorted(positions)
    assert re.search(rf"{new.ref}.*?2 interested", html, re.S)
    assert re.search(rf"{mid.ref}.*?1 interested", html, re.S)
    assert re.search(rf"{old.ref}.*?0 interested", html, re.S)
    assert "Withdrawn" in html and "Paused" in html and "Active" in html
    assert 'href="/brokerage/sell/new"' in html and "Post a deal" in html
    assert_clean_page(html)


def test_my_listings_empty(client, brk):
    broker = brk.member("broker")
    brk.login(client, broker)
    html = client.get("/brokerage/sell").data.decode()
    assert "You have not posted a deal yet." in html and 'href="/brokerage/sell/new"' in html


# --- editing ---------------------------------------------------------------------------------------
def test_owner_edits_a_deal(client, brk):
    seller = brk.member("seller")
    listing = brk.listing(seller, state="TX", delivery_point="Houston Hub")
    brk.login(client, seller)
    r = client.get(f"/brokerage/sell/{listing.ref}/edit")
    html = r.data.decode()
    assert r.status_code == 200 and f"Edit {listing.ref}" in html
    assert 'value="1000"' in html and 'value="2027-01-01"' in html and 'value="Houston Hub"' in html
    assert 'name="total_value" value=""' in html  # 1000 x 50 = 50,000: shown blank so it follows the price
    assert f'action="/brokerage/sell/{listing.ref}/edit"' in html
    assert_clean_page(html)
    r = client.post(f"/brokerage/sell/{listing.ref}/edit",
                    data=form(quantity="2,000", price="55", region="PJM", state="", details=""))
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/brokerage/deals/{listing.ref}")
    db.session.refresh(listing)
    assert listing.quantity == 2000.0 and listing.price == 55.0 and listing.total_value == 110000.0
    assert listing.region == "PJM" and listing.state is None and listing.details is None
    assert listing.owner_id == seller.id and listing.updated_at is not None and listing.status == "active"
    assert f"Saved {listing.ref}." in client.get(r.headers["Location"]).data.decode()


def test_edit_works_with_lowercase_ref(client, brk):
    seller = brk.member("seller")
    listing = brk.listing(seller)
    brk.login(client, seller)
    assert client.get(f"/brokerage/sell/{listing.ref.lower()}/edit").status_code == 200


def test_edit_errors_keep_the_listing_unchanged(client, brk):
    seller = brk.member("seller")
    listing = brk.listing(seller)
    brk.login(client, seller)
    r = client.post(f"/brokerage/sell/{listing.ref}/edit", data=form(quantity="nan", term_months="400"))
    html = r.data.decode()
    assert r.status_code == 400 and 'value="nan"' in html and "Whole months, 1 to 360." in html
    db.session.refresh(listing)
    assert listing.quantity == 1000.0 and listing.term_months == 12


def test_other_member_gets_404_on_edit_and_status(client, brk):
    seller, other = brk.member("seller"), brk.member("seller")
    broker = brk.member("broker")
    listing = brk.listing(seller)
    for who in (other, broker):
        brk.login(client, who)
        assert client.get(f"/brokerage/sell/{listing.ref}/edit").status_code == 404
        assert client.post(f"/brokerage/sell/{listing.ref}/edit", data=form(quantity="9")).status_code == 404
        assert client.post(f"/brokerage/sell/{listing.ref}/status", data={"status": "closed"}).status_code == 404
        brk.logout(client)
    db.session.refresh(listing)
    assert listing.quantity == 1000.0 and listing.status == "active"


def test_unknown_ref_is_404(client, brk):
    seller = brk.member("seller")
    brk.login(client, seller)
    assert client.get("/brokerage/sell/D-NOPE2/edit").status_code == 404
    assert client.post("/brokerage/sell/D-NOPE2/status", data={"status": "paused"}).status_code == 404


def test_listing_in_another_workspace_is_404(client, brk, make_workspace, make_user):
    seller = brk.member("seller")
    elsewhere = make_workspace("elsewhere")
    outsider = Member(workspace_id=elsewhere.id, user_id=make_user("out@test.local", None).id,
                      phone_e164=seller.phone_e164, pin_hash="x", display_name="Out Sider", handle=seller.handle,
                      role="seller")
    db.session.add(outsider)
    db.session.flush()
    stray = Listing(workspace_id=elsewhere.id, owner_id=outsider.id, ref="D-ZZZZZ", energy_type="power",
                    region="ERCOT", quantity=1.0, quantity_unit="MWh", start_date=dt.date(2027, 1, 1), term_months=1)
    db.session.add(stray)
    db.session.commit()
    brk.login(client, seller)
    assert client.get("/brokerage/sell/D-ZZZZZ/edit").status_code == 404
    assert client.post("/brokerage/sell/D-ZZZZZ/status", data={"status": "paused"}).status_code == 404
    assert client.get("/brokerage/deals/D-ZZZZZ").status_code == 404
    assert "D-ZZZZZ" not in client.get("/brokerage/sell").data.decode()
    assert stray.status == "active"


@pytest.mark.parametrize("role", ["broker", "buyer", "seller"])
def test_manager_can_edit_and_change_status(client, brk, role):
    seller = brk.member("seller")
    mgr = brk.member(role, manager=True, name="Manager Person")
    listing = brk.listing(seller)
    brk.login(client, mgr)
    html = client.get(f"/brokerage/sell/{listing.ref}/edit").data.decode()
    assert f"Buyers see your deal as {seller.public_label}." in html  # the owner's label, not the manager's
    r = client.post(f"/brokerage/sell/{listing.ref}/edit", data=form(quantity="3000"))
    assert r.status_code == 302
    r = client.post(f"/brokerage/sell/{listing.ref}/status", data={"status": "paused"})
    assert r.status_code == 302
    db.session.refresh(listing)
    assert listing.quantity == 3000.0 and listing.status == "paused" and listing.owner_id == seller.id


# --- status ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("status, words", [("paused", "paused"), ("under_contract", "under contract"),
                                           ("closed", "closed"), ("withdrawn", "withdrawn")])
def test_owner_changes_status(client, brk, status, words):
    seller = brk.member("seller")
    listing = brk.listing(seller)
    brk.login(client, seller)
    r = client.post(f"/brokerage/sell/{listing.ref}/status", data={"status": status})
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/brokerage/deals/{listing.ref}")
    db.session.refresh(listing)
    assert listing.status == status
    assert f"{listing.ref} is now {words}." in client.get(r.headers["Location"]).data.decode()
    r = client.post(f"/brokerage/sell/{listing.ref}/status", data={"status": "active"})
    db.session.refresh(listing)
    assert listing.status == "active"


@pytest.mark.parametrize("bad", ["", "deleted", "ACTIVE", "sold"])
def test_status_refuses_unknown_values(client, brk, bad):
    seller = brk.member("seller")
    listing = brk.listing(seller, status="paused")
    brk.login(client, seller)
    r = client.post(f"/brokerage/sell/{listing.ref}/status", data={"status": bad})
    assert r.status_code == 302
    db.session.refresh(listing)
    assert listing.status == "paused"
    assert "Pick a status from the list." in client.get(r.headers["Location"]).data.decode()


def test_status_same_value_says_so(client, brk):
    seller = brk.member("seller")
    listing = brk.listing(seller)
    brk.login(client, seller)
    r = client.post(f"/brokerage/sell/{listing.ref}/status", data={"status": "active"}, follow_redirects=True)
    assert f"{listing.ref} is already active." in r.data.decode()


def test_status_is_post_only(client, brk):
    seller = brk.member("seller")
    listing = brk.listing(seller)
    brk.login(client, seller)
    assert client.get(f"/brokerage/sell/{listing.ref}/status").status_code == 405
