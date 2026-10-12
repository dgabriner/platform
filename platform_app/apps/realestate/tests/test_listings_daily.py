"""Saved listings: drive time, filters, and the listings CSV. No network."""
from io import BytesIO
from types import SimpleNamespace

import pytest

from platform_app.apps.realestate.import_listings import import_listings_csv, parse_listings_csv
from platform_app.apps.realestate.listings import HUNT_QUERY, apply_listing_query, listing_filters
from platform_app.apps.realestate.models.property import Property
from platform_app.core.testing import BAD_NUMBERS, make_row

CSV = (
    "name,price,acres,drive_time,notes,status\n"
    "Valley parcel (fake),\"$275,000\",12,4 hours,Well on site,watching\n"
    "Ridge lot (fake),900000,8,90,Too steep,passed\n"
)


def _row(**kw):
    base = dict(name="Parcel", status="watching", price=280000.0, acreage=10.0, drive_minutes=180)
    base.update(kw)
    return make_row(Property, **base)


def test_model_stores_drive_minutes(db):
    prop = _row(name="Drive test (fake)", drive_minutes=210)
    assert prop.drive_minutes == 210
    assert db.session.get(Property, prop.id).drive_minutes == 210


def _fake(**kw):
    base = dict(name="Parcel", status="watching", price=280000.0, acreage=10.0, drive_minutes=180)
    base.update(kw)
    return SimpleNamespace(**base)


def test_hunt_filter_and_price_sort():
    cheap = _fake(name="Cheap", price=210000, acreage=8, drive_minutes=200)
    mid = _fake(name="Mid", price=300000, acreage=15, drive_minutes=100)
    far = _fake(name="Far", price=250000, acreage=12, drive_minutes=300)
    huge = _fake(name="Huge", price=250000, acreage=40, drive_minutes=90)
    pricey = _fake(name="Pricey", price=800000, acreage=10, drive_minutes=60)
    filters = listing_filters(HUNT_QUERY)
    got = [p.name for p in apply_listing_query([pricey, far, huge, mid, cheap], filters)]
    assert got == ["Cheap", "Mid"]


def test_status_filter_keeps_sort_with_missing_drive_last():
    a = _fake(name="A", status="visited", drive_minutes=40, price=1)
    b = _fake(name="B", status="watching", drive_minutes=10, price=1)
    c = _fake(name="C", status="visited", drive_minutes=None, price=1)
    filters = listing_filters({"status": "visited", "sort": "drive", "order": "asc"})
    assert [p.name for p in apply_listing_query([c, b, a], filters)] == ["A", "C"]


def test_parse_hours_money_and_status():
    rows, errors = parse_listings_csv(CSV)
    assert not [e for e in errors if e.startswith("line")]
    assert rows[0]["price"] == 275000
    assert rows[0]["acreage"] == 12
    assert rows[0]["drive_minutes"] == 240
    assert rows[0]["status"] == "watching"
    assert rows[1]["status"] == "passed"
    bad, errs = parse_listings_csv("name,status\nLot,maybe\n")
    assert bad == [] and any("status" in e for e in errs)


def test_import_upserts_by_name(app, db):
    with app.test_request_context("/"):
        first = import_listings_csv(CSV)
        assert first["added"] == 2
        second = import_listings_csv(
            "name,price,status\nvalley parcel (fake),260000,visited\n"
        )
        assert second["updated"] == 1 and second["added"] == 0
    rows = db.session.execute(db.select(Property).order_by(Property.name)).scalars().all()
    assert len(rows) == 2
    valley = next(p for p in rows if p.price == 260000)
    assert valley.status == "visited" and valley.drive_minutes == 240 and valley.acreage == 12


def test_home_filters_and_import_page(client, login, member, viewer):
    _row(name="Kept listing (fake)", price=220000, acreage=9, drive_minutes=120, status="watching")
    _row(name="Passed listing (fake)", price=220000, acreage=9, drive_minutes=120, status="passed")
    login(viewer)
    html = client.get("/realestate/?status=watching&sort=price&order=asc").get_data(as_text=True)
    assert "Kept listing (fake)" in html and "Passed listing (fake)" not in html
    assert "Acreage hunt" in html and 'data-listing-filters' in html
    denied = client.post(
        "/realestate/listings/import",
        data={"file": (BytesIO(CSV.encode()), "listings.csv")},
        content_type="multipart/form-data",
    )
    assert denied.status_code == 403
    client.post("/logout")
    login(member)
    ok = client.post(
        "/realestate/listings/import",
        data={"file": (BytesIO(CSV.encode()), "listings.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    body = ok.get_data(as_text=True)
    assert ok.status_code == 200 and "Listings import" in body
    assert "Valley parcel (fake)" in body and "240 min" in body


def _line_errors(errors):
    return [e for e in errors if e.startswith("line")]


@pytest.mark.parametrize("bad", [b for b in BAD_NUMBERS if str(b).strip()])
def test_listings_price_rejects_bad_numbers(bad):
    """A blank price cell is optional. Every other BAD_NUMBERS token is a line error."""
    rows, errors = parse_listings_csv(f"name,price\nPrice check (fake),{bad}\n")
    assert rows == [], bad
    assert len(_line_errors(errors)) == 1 and "price" in errors[0], (bad, errors)


def test_parse_rejects_non_finite_and_negative_price():
    for bad in ("nan", "inf", "1e400", "-1"):
        rows, errors = parse_listings_csv(f"name,price\nPrice check (fake),{bad}\n")
        assert rows == [], bad
        assert len(_line_errors(errors)) == 1 and "price" in errors[0], (bad, errors)


def test_parse_rejects_non_finite_and_negative_acres():
    for bad in ("nan", "inf", "1e400", "-1"):
        rows, errors = parse_listings_csv(f"name,acres\nAcres check (fake),{bad}\n")
        assert rows == [], bad
        assert len(_line_errors(errors)) == 1 and "acres" in errors[0], (bad, errors)


def test_parse_drive_time_forms():
    good = {"240": 240, "0": 0, "1440": 1440, "90 min": 90, "4 hours": 240, "4h": 240,
            "2 hrs": 120, "1.5 hrs": 90, "4h 30m": 270, "4h30m": 270}
    for raw, minutes in good.items():
        rows, errors = parse_listings_csv(f"name,drive\nDrive check (fake),{raw}\n")
        assert rows and rows[0]["drive_minutes"] == minutes, (raw, rows, errors)
    for bad in ("-30", "4h30", "1441", "25h", "4h 75m", "nan", "about 2", "2.5", "1e3"):
        rows, errors = parse_listings_csv(f"name,drive\nDrive check (fake),{bad}\n")
        assert rows == [] and len(_line_errors(errors)) == 1 and "drive" in errors[0], (bad, errors)


def test_parse_oversized_cell_is_a_file_error_not_a_crash():
    rows, errors = parse_listings_csv("name,notes\nBig (fake)," + "x" * (200 * 1024) + "\n")
    assert rows == [] and errors and errors[0].startswith("CSV could not be read")


def test_admin_drive_minutes_bounded():
    from platform_app.apps.realestate.admin.properties import PropertyAdmin
    ranges = [v for v in PropertyAdmin.form_args["drive_minutes"]["validators"]
              if v.__class__.__name__ == "NumberRange"]
    assert ranges and ranges[0].min == 0 and ranges[0].max == 1440
