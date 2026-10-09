"""C7 against the report's Real Estate acceptance row, offline: the bot posts candidates with a
scoped token, a new match reaches the SMS stub in the same job run as the inbox, the dossier
shows every field with source and as-of date, and no Zillow or MLS data is stored."""
import re

from platform_app.apps.realestate.import_sheet import import_sheet_csv
from platform_app.apps.realestate.models.change import Change
from platform_app.apps.realestate.models.property import Property
from platform_app.apps.realestate.sms import SMS_MAX_CHARS, sms_text
from platform_app.core.jobs import run_pending
from platform_app.core.models import Job, Notification
from platform_app.core.utils import to_local, utcnow

from ._c7 import FIXTURES, ring_area, sheet


def _ws():
    from platform_app.core.workspaces import ensure_default_workspace
    return ensure_default_workspace().id


def test_bot_candidate_new_match_reaches_inbox_and_sms_stub_in_one_run(client, db, member, scoped_token):
    ring_area(db)
    bot = scoped_token(["properties:write", "properties:read"], ceiling="member")
    inside = {"name": "Bot candidate Putah Creek (fake)", "price": 300000, "acreage": 12,
              "latitude": 38.50, "longitude": -122.00, "county": "Example County", "state": "CA"}
    outside = {**inside, "name": "Bot candidate Shasta (fake)", "latitude": 40.80, "longitude": -122.10}
    assert client.post("/api/v1/properties", json=outside, headers=bot).status_code == 201  # no alert, no job
    assert client.post("/api/v1/properties", json=inside, headers=bot).status_code == 201
    assert run_pending() == 1                                       # one refresh cycle
    job = db.session.execute(db.select(Job).filter_by(name="realestate_change_alerts")).scalar_one()
    assert job.status == "done"
    sms = job.result["sms_stub"]
    assert len(sms) == 1 and sms[0]["delivered"] is False and sms[0]["mode"] == "stub"
    assert sms[0]["body"].startswith("Real Estate: New match in Example 3 hour ring from SF (fake): "
                                     "Bot candidate Putah Creek (fake).")
    assert len(sms[0]["body"]) <= SMS_MAX_CHARS
    titles = db.session.execute(db.select(Notification.title).filter_by(user_id=member.id)).scalars().all()
    assert titles == ["New match in Example 3 hour ring from SF (fake): Bot candidate Putah Creek (fake)"]
    src = {c.source for c in db.session.execute(db.select(Change)).scalars()}
    assert src == {"api"}


def test_sms_text_fits_one_segment():
    t = sms_text("New match in Example ring (fake): " + "Long name " * 30, "$1, 2 acres.")
    assert len(t) <= SMS_MAX_CHARS and len(t) >= SMS_MAX_CHARS - 3 and t.endswith("...")
    assert sms_text("Price drop: X", "$2 to $1.") == "Real Estate: Price drop: X. $2 to $1."


def test_dossier_every_field_has_source_and_as_of(client, login, db, viewer, member, token_for):
    ws = _ws()
    import_sheet_csv(sheet("master_tracker_v1.csv"), workspace_id=ws)
    import_sheet_csv(sheet("master_tracker_v2.csv"), workspace_id=ws)
    p1 = db.session.execute(db.select(Property).filter_by(source_ref="ref:r-001")).scalar_one()
    d = client.get(f"/api/v1/properties/{p1.id}/detail", headers=token_for(viewer)).json
    prov = {f["field"]: f for f in d["provenance"]}
    assert set(prov) == {"kind", "apn", "address", "county", "state", "acreage", "drive_minutes",
                         "coordinates", "price", "price_per_acre", "status", "listing_status", "listing_url"}
    assert prov["drive_minutes"]["value"] is None  # the tracker sheet has no drive time
    for f in prov.values():                                     # set fields carry both, unset neither
        assert (f["value"] is None) == (f["source"] is None) == (f["as_of"] is None), f
    assert prov["price"] == {"field": "price", "label": "Price", "value": 455000.0,
                             "source": "tracker sheet", "as_of": "2026-10-01"}
    assert (prov["listing_status"]["value"], prov["listing_status"]["as_of"]) == ("pending", "2026-10-01")
    assert (prov["county"]["source"], prov["county"]["as_of"]) == ("tracker sheet", "2026-10-01")
    assert (prov["price_per_acre"]["value"], prov["price_per_acre"]["source"]) == (22750.0, "derived")
    assert prov["status"]["as_of"] == "2026-09-01"               # unchanged since the first import
    assert prov["apn"]["value"] is None and prov["address"]["source"] is None
    p2 = db.session.execute(db.select(Property).filter_by(source_ref="ref:r-002")).scalar_one()
    prov2 = {f["field"]: f for f in client.get(f"/api/v1/properties/{p2.id}/detail",
                                               headers=token_for(viewer)).json["provenance"]}
    assert (prov2["apn"]["value"], prov2["apn"]["as_of"]) == ("012-345-678", "2026-09-15")

    login(member)
    client.post("/realestate/", data={"name": "Hand added (fake)", "price": "100000", "county": "Sample County"})
    mine = db.session.execute(db.select(Property).filter_by(name="Hand added (fake)")).scalar_one()
    html = client.get(f"/realestate/{mine.id}").data.decode()
    assert "data-dossier" in html and "data-layers-gap" in html
    row = re.search(r'data-provenance="county">(.*?)</tr>', html, re.S).group(1)
    today = to_local(utcnow()).date().isoformat()                # DISPLAY_TZ, as the page shows
    assert "app page" in row and today in row


def test_no_zillow_or_mls_data_stored(app, db):
    banned = re.compile(r"zillow|redfin|realtor\.com|\bmls\b|zestimate|zpid", re.I)
    for f in FIXTURES.iterdir():
        assert not banned.search(f.read_text(encoding="utf-8")), f.name
    csv_text = ("Name,MLS #,Zestimate,Description,Photos,Days on Market,Broker Remarks,Price\n"
                "Example MLS test (fake),ML81234567,512345,Charming fake ranch,http://img.example/1.jpg,"
                "12,Call agent (fake),400000\n")
    r = import_sheet_csv(csv_text, workspace_id=_ws())
    assert r["created"] == 1
    assert r["ignored_columns"] == ["MLS #", "Zestimate", "Description", "Photos", "Days on Market", "Broker Remarks"]
    p = db.session.execute(db.select(Property)).scalar_one()
    stored = " ".join(str(getattr(p, c.name)) for c in Property.__table__.columns)
    stored += " ".join(f"{c.old_value} {c.new_value}" for c in db.session.execute(db.select(Change)).scalars())
    for value in ("ML81234567", "512345", "Charming", "img.example", "Call agent"):
        assert value not in stored
