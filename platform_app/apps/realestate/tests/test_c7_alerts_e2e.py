"""C7 change alerts end to end: a write (sheet import, page, API) records re_changes rows in the
same transaction, queues the realestate_change_alerts job, and the job puts one inbox
notification per active workspace member, once."""
from io import BytesIO

from platform_app.apps.realestate.changes import notify_pending_changes
from platform_app.apps.realestate.import_sheet import import_sheet_csv
from platform_app.apps.realestate.models.change import Change
from platform_app.apps.realestate.models.property import Property
from platform_app.core.jobs import run_pending
from platform_app.core.models import Job, Notification

from ._c7 import ring_area, sheet


def _ws():
    from platform_app.core.workspaces import ensure_default_workspace
    return ensure_default_workspace().id


def _alert_kinds(db):
    return sorted((c.kind, db.session.get(Property, c.property_id).source_ref)
                  for c in db.session.execute(db.select(Change).where(Change.alert.is_(True))).scalars())


def _titles(db, user):
    return sorted(db.session.execute(db.select(Notification.title).where(
        Notification.user_id == user.id, Notification.kind == "realestate")).scalars())


def test_sheet_imports_to_inbox_end_to_end(client, login, db, member, viewer, make_user, make_workspace):
    gone = make_user("gone@test.local", "member")
    gone.active = False
    outsider = make_user("outsider@test.local", "owner", workspace=make_workspace("other-re"))
    db.session.commit()
    ring_area(db)
    login(member)

    def upload(name):
        return client.post("/realestate/import", data={"file": (BytesIO(sheet(name).encode()), name)},
                           content_type="multipart/form-data", follow_redirects=True).data.decode()

    html = upload("master_tracker_v1.csv")
    assert "Sheet import: 3 new, 0 updated, 0 unchanged, 2 alerts." in html
    assert _alert_kinds(db) == [("area_match", "ref:r-001"), ("area_match", "ref:r-002")]
    assert db.session.execute(db.select(db.func.count(Job.id)).filter_by(name="realestate_change_alerts")).scalar() == 1
    assert run_pending() >= 1
    expect_v1 = ["New match in Example 3 hour ring from SF (fake): Example Dry Creek parcel (fake)",
                 "New match in Example 3 hour ring from SF (fake): Example Oak Knoll orchard (fake)"]
    assert _titles(db, member) == expect_v1 and _titles(db, viewer) == expect_v1
    assert _titles(db, gone) == [] and _titles(db, outsider) == []   # inactive user, other workspace

    html = upload("master_tracker_v2.csv")
    assert "Sheet import: 3 new, 1 updated, 2 unchanged, 3 alerts." in html
    run_pending()
    new = sorted(set(_titles(db, viewer)) - set(expect_v1))
    assert new == ["Listing status: Example Oak Knoll orchard (fake)",
                   "New match in Example 3 hour ring from SF (fake): Example Putah Creek acreage (fake)",
                   "Price drop: Example Oak Knoll orchard (fake)"]
    drop = db.session.execute(db.select(Notification).where(
        Notification.user_id == viewer.id, Notification.title.like("Price drop%"))).scalar_one()
    assert drop.body == "$480,000 to $455,000 (-5.2%), $22,750/acre."
    p1 = db.session.execute(db.select(Property).filter_by(source_ref="ref:r-001")).scalar_one()
    assert drop.url == f"/realestate/{p1.id}"
    ch = db.session.execute(db.select(Change).filter_by(property_id=p1.id, kind="price_drop")).scalar_one()
    assert (ch.source, str(ch.observed_on), ch.old_value, ch.new_value) == ("import", "2026-10-01", "480000.00", "455000.00")

    html = upload("master_tracker_v2.csv")                            # same file again
    assert "0 new, 0 updated, 6 unchanged, 0 alerts." in html
    assert run_pending() == 0                                          # nothing queued
    assert len(_titles(db, viewer)) == 5 and len(_titles(db, member)) == 5

    inbox = client.get("/notifications/").data.decode()
    assert "Price drop: Example Oak Knoll orchard (fake)" in inbox and f'href="/realestate/{p1.id}"' in inbox
    detail = client.get(f"/realestate/{p1.id}").data.decode()
    assert detail.count('data-row="price-point"') == 2 and "$455,000" in detail and "$480,000" in detail
    assert 'data-area-match="' in detail and 'data-change="price_drop"' in detail
    home = client.get("/realestate/").data.decode()
    assert 'data-kind="price_drop"' in home and 'data-kind="area_match"' in home


def test_notify_delivers_each_change_once(app, db, member, viewer):
    ws = _ws()
    p = Property(name="Once (fake)", price=300000.0, workspace_id=ws)
    db.session.add(p)
    db.session.commit()
    p.price = 280000.0
    db.session.commit()
    assert notify_pending_changes() == {"pending": 1, "delivered": 1, "notifications": 2, "skipped": 0,
                                        "sms_stub": []}     # a price drop is inbox only
    assert notify_pending_changes() == {"pending": 0, "delivered": 0, "notifications": 0, "skipped": 0,
                                        "sms_stub": []}
    c = db.session.execute(db.select(Change).filter_by(kind="price_drop")).scalar_one()
    assert c.notified_at is not None


def test_which_changes_alert(app, db, member):
    ws = _ws()
    area = ring_area(db)
    p = Property(name="Edge case (fake)", price=520000.0, acreage=20.0, latitude=38.40, longitude=-122.70,
                 status="new", workspace_id=ws)
    db.session.add(p)
    db.session.commit()
    kinds = lambda: [(c.kind, c.alert) for c in db.session.execute(  # noqa: E731
        db.select(Change).where(Change.property_id == p.id).order_by(Change.id)).scalars()]
    assert kinds() == [("created", False)]                    # over the area's max price: no match
    p.price = 540000.0
    db.session.commit()
    assert kinds()[-1] == ("price_rise", False)               # a rise is history, not an alert
    p.price = 495000.0
    db.session.commit()
    assert kinds()[-2:] == [("price_drop", True), ("area_match", True)]   # cut under the limit
    p.price = 490000.0
    db.session.commit()
    assert kinds()[-1] == ("price_drop", True)                # still matching: no second area_match
    p.latitude, p.longitude = 41.5, -122.3
    db.session.commit()
    p.notes = "moved out (fake)"
    db.session.commit()
    assert kinds()[-1] == ("price_drop", True)                # leaving an area or a notes edit: nothing
    p.status, p.listing_status = "visited", "sold"
    db.session.commit()
    assert kinds()[-2:] == [("status", True), ("listing_status", True)]
    area.enabled = False
    db.session.commit()
    p.latitude, p.longitude = 38.40, -122.70
    db.session.commit()
    assert kinds()[-1] == ("listing_status", True)            # disabled area: no match recorded
    first_price_drop = db.session.execute(db.select(Change).filter_by(property_id=p.id, kind="price_drop")
                                          .order_by(Change.id)).scalars().first()
    assert first_price_drop.watch_area_id is None and first_price_drop.source == "app"


def test_page_and_api_writes_queue_the_job(client, login, db, member, token_for):
    hm = token_for(member)
    r = client.post("/api/v1/properties", json={"name": "Api (fake)", "price": 100000}, headers=hm)
    assert r.status_code == 201
    pid = r.json["id"]
    assert db.session.execute(db.select(db.func.count(Job.id))).scalar() == 0   # create alone: no alert
    assert client.patch(f"/api/v1/properties/{pid}", json={"price": 90000, "listing_status": "pending"},
                        headers=hm).status_code == 200
    assert db.session.execute(db.select(db.func.count(Job.id)).filter_by(name="realestate_change_alerts")).scalar() == 1
    sources = {c.source for c in db.session.execute(db.select(Change).filter_by(property_id=pid)).scalars()}
    assert sources == {"api"}
    login(member)
    r = client.post(f"/realestate/{pid}/edit", data={"name": "Api (fake)", "status": "watching", "price": "90000"})
    assert r.status_code in (200, 302)
    st = db.session.execute(db.select(Change).filter_by(property_id=pid, kind="status")).scalar_one()
    assert (st.old_value, st.new_value, st.source) == ("new", "watching", "page")
    # the page form did not post listing_status, so it is kept, not cleared
    assert db.session.get(Property, pid).listing_status == "pending"
    run_pending()
    assert {n.title for n in db.session.execute(db.select(Notification)).scalars()} == {
        "Price drop: Api (fake)", "Listing status: Api (fake)", "Shortlist status: Api (fake)"}
    changes = client.get(f"/api/v1/properties/changes?property_id={pid}", headers=hm).json
    assert [c["kind"] for c in changes] == ["status", "listing_status", "price_drop", "created"]
    assert all(c["notified_at"] for c in changes if c["kind"] != "created")


def test_changes_are_workspace_scoped_and_cascade(client, db, member, token_for, make_workspace):
    other = make_workspace("other-changes")
    theirs = Property(name="Theirs (fake)", price=1.0, workspace_id=other.id)
    db.session.add(theirs)
    db.session.commit()
    theirs.price = 0.5
    db.session.commit()
    assert client.get("/api/v1/properties/changes", headers=token_for(member)).json == []
    db.session.delete(theirs)
    db.session.commit()
    assert db.session.execute(db.select(db.func.count(Change.id))).scalar() == 0


def test_import_alerts_counted_per_import(app, db, member):
    ring_area(db)
    r = import_sheet_csv(sheet("master_tracker_v1.csv"), workspace_id=_ws())
    assert r["alerts"] == 2
