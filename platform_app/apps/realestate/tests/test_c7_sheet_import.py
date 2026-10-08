"""C7 tracker sheet CSV import: parsing, matching, idempotent re-import, caps, page and API."""
from io import BytesIO

import pytest

from platform_app.apps.realestate.import_sheet import (
    MAX_IMPORT_ROWS, MAX_UPLOAD_BYTES, ImportLimitError, decode_upload, import_sheet_csv,
    parse_sheet_csv,
)
from platform_app.apps.realestate.models.property import Property

from ._c7 import sheet

API = "/api/v1/properties/import"


def _ws():
    from platform_app.core.workspaces import ensure_default_workspace
    return ensure_default_workspace().id


def _by_ref(db, ref):
    return db.session.execute(db.select(Property).filter_by(source_ref=ref)).scalar_one()


def test_parse_fixture_v1_headers_values_and_errors():
    rows, errors, ignored = parse_sheet_csv(sheet("master_tracker_v1.csv"))
    assert [k for _, _, k in rows] == ["ref:r-001", "ref:r-002", "ref:r-003"]
    assert errors == ["line 5: price must be a number (got 'call')"]
    assert ignored == ["Price/Acre", "Agent Phone"]          # never stored
    r1, r2, r3 = (f for _, f, _ in rows)
    assert r1["price"] == 480000.0 and r1["acreage"] == 20.0 and r1["status"] == "watching"
    assert r1["listing_status"] == "active" and r1["kind"] == "listing"
    assert r1["listing_url"] == "https://example.com/fake/r-001"
    assert r2["kind"] == "parcel" and r2["apn"] == "012-345-678" and r2["acreage"] == 10.0
    assert str(r2["source_updated_on"]) == "2026-09-15" and "listing_url" not in r2
    assert r3["notes"].startswith("'=HYPERLINK(")           # formula-safe text


@pytest.mark.parametrize("cell,expected", [
    ("Status\nwatch", {"status": "watching"}), ("Status\nPending", {"listing_status": "pending"}),
    ("Status\nUnder Contract", {"listing_status": "pending"}), ("Stage\npass", {"status": "passed"}),
    ("Market Status\noff-market", {"listing_status": "off_market"}),
])
def test_status_routing(cell, expected):
    head, val = cell.split("\n")
    rows, errors, _ = parse_sheet_csv(f"Name,{head}\nX (fake),{val}\n")
    assert errors == [] and {k: v for k, v in rows[0][1].items() if k != "name"} == expected


@pytest.mark.parametrize("csv_text,message", [
    ("Name,Status\nX,maybe\n", "unknown status"),
    ("Name,Lat,Lon\nX,91,-120\n", "latitude must be between"),
    ("Name,Lat\nX,38\n", "latitude and longitude go together"),
    ("Name,URL\nX,javascript:alert(1)\n", "url must start with"),
    ("Name,Type\nX,house\n", "type must be listing or parcel"),
    ("Name,Acres\nX,-3\n", "acreage must be a finite number"),
    ("Name,Price\nX,nan\n", "price must be a finite number"),
    ("Name,Updated\nX,yesterday\n", "updated must be"),
    ("Name,Price\n,100\n", "name is required"),
])
def test_bad_cells_are_line_errors(csv_text, message):
    rows, errors, _ = parse_sheet_csv(csv_text)
    assert rows == [] and len(errors) == 1 and errors[0].startswith("line 2: ") and message in errors[0]


def test_needs_name_column_and_rejects_duplicate_keys():
    assert parse_sheet_csv("Price,Acres\n1,2\n")[1] == ["CSV needs a name column (for example Name or Property)"]
    rows, errors, _ = parse_sheet_csv("ID,Name\nA,One (fake)\na,Two (fake)\n,Three (fake)\n,three (fake)\n")
    assert [k for _, _, k in rows] == ["ref:a", "name:three (fake)"]
    assert errors == ["line 3: same row as line 2 (ref match)", "line 5: same row as line 4 (name match)"]


def test_caps():
    with pytest.raises(ImportLimitError, match="too large"):
        decode_upload(b"x" * (MAX_UPLOAD_BYTES + 1))
    big = "Name\n" + "".join(f"Row {i} (fake)\n" for i in range(MAX_IMPORT_ROWS + 1))
    with pytest.raises(ImportLimitError, match="Too many rows"):
        parse_sheet_csv(big)
    ok = "Name\n" + "".join(f"Row {i} (fake)\n" for i in range(MAX_IMPORT_ROWS))
    assert len(parse_sheet_csv(ok)[0]) == MAX_IMPORT_ROWS


def test_import_v1_then_v2_is_an_upsert_and_reimport_is_a_no_op(app, db):
    ws = _ws()
    r = import_sheet_csv(sheet("master_tracker_v1.csv"), workspace_id=ws)
    assert (r["created"], r["updated"], r["unchanged"], len(r["errors"])) == (3, 0, 0, 1)
    p1 = _by_ref(db, "ref:r-001")
    assert p1.source == "sheet" and str(p1.source_updated_on) == "2026-09-01" and p1.price_per_acre == 24000.0
    r = import_sheet_csv(sheet("master_tracker_v2.csv"), workspace_id=ws)
    assert (r["created"], r["updated"], r["unchanged"], r["errors"]) == (3, 1, 2, [])
    assert _by_ref(db, "ref:r-001").price == 455000.0 and _by_ref(db, "ref:r-001").listing_status == "pending"
    r = import_sheet_csv(sheet("master_tracker_v2.csv"), workspace_id=ws)
    assert (r["created"], r["updated"], r["unchanged"], r["alerts"]) == (0, 0, 6, 0)
    assert db.session.execute(db.select(db.func.count(Property.id))).scalar() == 6


def test_empty_cell_keeps_value_and_manual_row_is_adopted(app, db):
    ws = _ws()
    manual = Property(name="Example Manual pick (fake)", price=100000.0, acreage=5.0, notes="mine", workspace_id=ws)
    db.session.add(manual)
    db.session.commit()
    r = import_sheet_csv("Name,Price,Acres,Notes\nexample manual pick (fake),95000,,\n", workspace_id=ws)
    assert (r["created"], r["updated"]) == (0, 1)
    db.session.refresh(manual)
    assert manual.price == 95000.0 and manual.acreage == 5.0 and manual.notes == "mine"
    assert manual.source_ref == "name:example manual pick (fake)"
    assert manual.name == "example manual pick (fake)"          # the sheet's spelling wins


def test_two_manual_rows_with_one_name_need_an_id(app, db):
    ws = _ws()
    for _ in range(2):
        db.session.add(Property(name="Twin (fake)", workspace_id=ws))
    db.session.commit()
    r = import_sheet_csv("Name,Price\nTwin (fake),1\n", workspace_id=ws)
    assert r["created"] == 0 and "add an id column" in r["errors"][0]


def test_import_is_workspace_scoped(app, db, make_workspace):
    other = make_workspace("other-sheet")
    import_sheet_csv("ID,Name,Price\nR-1,Theirs (fake),100\n", workspace_id=other.id)
    r = import_sheet_csv("ID,Name,Price\nR-1,Mine (fake),200\n", workspace_id=_ws())
    assert r["created"] == 1
    names = dict(db.session.execute(db.select(Property.name, Property.price)).all())
    assert names == {"Theirs (fake)": 100.0, "Mine (fake)": 200.0}


def test_page_import_is_member_only(client, login, viewer, db):
    data = {"file": (BytesIO(sheet("master_tracker_v1.csv").encode()), "tracker.csv")}
    login(viewer)
    assert client.post("/realestate/import", data=data, content_type="multipart/form-data").status_code == 403
    assert 'data-import-form="sheet"' not in client.get("/realestate/").data.decode()
    assert db.session.execute(db.select(db.func.count(Property.id))).scalar() == 0


def test_page_import(client, login, member, db):
    login(member)
    data = {"file": (BytesIO(sheet("master_tracker_v1.csv").encode()), "tracker.csv")}
    r = client.post("/realestate/import", data=data, content_type="multipart/form-data", follow_redirects=True)
    html = r.data.decode()
    assert r.status_code == 200 and "Sheet import: 3 new, 0 updated, 0 unchanged, 0 alerts." in html
    assert "1 rows skipped: line 5: price must be a number" in html
    assert 'data-import-form="sheet"' in html and "Example Oak Knoll orchard (fake)" in html
    big = {"file": (BytesIO(b"Name\n" + b"x" * MAX_UPLOAD_BYTES), "big.csv")}
    assert client.post("/realestate/import", data=big, content_type="multipart/form-data").status_code == 400


def test_api_import_roles_scopes_and_caps(client, db, member, viewer, token_for, scoped_token):
    body = sheet("master_tracker_v1.csv").encode()
    assert client.post(API, data=body, content_type="text/csv").status_code == 401
    assert client.post(API, data=body, content_type="text/csv", headers=token_for(viewer)).status_code == 403
    assert client.post(API, data=body, content_type="text/csv",
                       headers=scoped_token(["properties:read"])).status_code == 403
    r = client.post(API, data=body, content_type="text/csv", headers=scoped_token(["properties:write"]))
    assert r.status_code == 200, r.json
    assert (r.json["created"], r.json["alerts"], r.json["ignored_columns"]) == (3, 0, ["Price/Acre", "Agent Phone"])
    r = client.post(API, data={"file": (BytesIO(body), "t.csv")}, content_type="multipart/form-data",
                    headers=token_for(member))
    assert r.status_code == 200 and (r.json["created"], r.json["unchanged"]) == (0, 3)
    assert client.post(API, data=b"x" * (MAX_UPLOAD_BYTES + 1), content_type="text/csv",
                       headers=token_for(member)).status_code == 400
    assert client.post(API, data=b"", content_type="text/csv", headers=token_for(member)).status_code == 400
