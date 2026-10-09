"""C7 watch areas: page forms, API (roles, scopes, isolation), matches and the home filter."""
from platform_app.apps.realestate.models.property import Property
from platform_app.apps.realestate.models.watch_area import WatchArea

from ._c7 import SF, ring_area

API = "/api/v1/watch-areas"


def _ws():
    from platform_app.core.workspaces import ensure_default_workspace
    return ensure_default_workspace().id


def _props(db, ws):
    for name, lat, lon, price, acres in (("Near (fake)", 38.40, -122.70, 480000.0, 20.0),
                                         ("Mid (fake)", 38.95, -121.10, 210000.0, 10.0),
                                         ("Far (fake)", 41.50, -122.30, 350000.0, 40.0),
                                         ("Tiny (fake)", 37.00, -121.50, 150000.0, 2.0)):
        db.session.add(Property(name=name, latitude=lat, longitude=lon, price=price, acreage=acres, workspace_id=ws))
    db.session.commit()


def test_page_create_edit_delete_and_validation(client, login, db, member, viewer):
    login(member)
    form = {"name": "Ring (fake)", "center_lat": "37.7749", "center_lon": "-122.4194", "radius_miles": "150",
            "max_price": "500000", "min_acreage": "5", "enabled": "1"}
    assert client.post("/realestate/areas", data=form).status_code in (200, 302)
    area = db.session.execute(db.select(WatchArea)).scalar_one()
    assert (area.radius_miles, area.max_price, area.enabled, area.max_price_per_acre) == (150.0, 500000.0, True, None)
    for bad in ({"radius_miles": "0"}, {"radius_miles": "501"}, {"center_lat": "95"}, {"center_lon": ""},
                {"max_price": "-1"}, {"name": ""}):
        r = client.post("/realestate/areas", data={**form, **bad}, follow_redirects=True)
        assert r.status_code == 200
    assert db.session.execute(db.select(db.func.count(WatchArea.id))).scalar() == 1
    assert 'data-edit-area="%d"' % area.id in client.get(f"/realestate/areas/{area.id}/edit").data.decode()
    edit = {**form, "radius_miles": "60"}
    edit.pop("enabled")                                   # unchecked box turns the area off
    client.post(f"/realestate/areas/{area.id}/edit", data=edit)
    db.session.refresh(area)
    assert area.radius_miles == 60.0 and area.enabled is False
    client.post(f"/realestate/areas/{area.id}/delete")
    assert db.session.get(WatchArea, area.id) is None


def test_viewer_cannot_write_areas(client, login, db, viewer):
    area = ring_area(db)
    login(viewer)
    assert client.post("/realestate/areas", data={"name": "x"}).status_code == 403
    assert client.post(f"/realestate/areas/{area.id}/delete").status_code == 403
    assert client.get(f"/realestate/areas/{area.id}/edit").status_code == 403


def test_home_area_filter_lists_matches_nearest_first(client, login, db, viewer, make_workspace):
    ws = _ws()
    _props(db, ws)
    area = ring_area(db)
    login(viewer)
    home = client.get("/realestate/").data.decode()
    assert 'data-area-count="2"' in home and "Example 3 hour ring from SF (fake)" in home
    html = client.get(f"/realestate/?area={area.id}").data.decode()
    assert f'data-area-filter="{area.id}"' in html
    table = html.split('id="property-table"')[1]
    assert table.index("Near (fake)") < table.index("Mid (fake)")
    assert "Far (fake)" not in table and "Tiny (fake)" not in table
    assert "45.8</td>" in html and "108.2</td>" in html
    theirs = ring_area(db, workspace_id=make_workspace("other-areas").id, name="Theirs (fake)")
    assert client.get(f"/realestate/?area={theirs.id}").status_code == 404
    assert "Theirs (fake)" not in client.get("/realestate/").data.decode()


def test_api_crud_roles_scopes_isolation_and_matches(client, db, viewer, member, owner, token_for,
                                                     scoped_token, make_workspace):
    _props(db, _ws())
    body = {"name": "Ring (fake)", "center_lat": SF[0], "center_lon": SF[1], "radius_miles": 150,
            "max_price": 500000, "min_acreage": 5}
    assert client.post(API, json=body).status_code == 401
    assert client.post(API, json=body, headers=token_for(viewer)).status_code == 403
    assert client.post(API, json=body, headers=scoped_token(["properties:read"])).status_code == 403
    r = client.post(API, json=body, headers=token_for(member))
    assert r.status_code == 201 and r.json["enabled"] is True
    aid = r.json["id"]
    for bad in ({"radius_miles": 0}, {"radius_miles": 600}, {"center_lat": -91}, {"max_price": -5}):
        assert client.post(API, json={**body, **bad}, headers=token_for(member)).status_code == 422, bad
    m = client.get(f"{API}/{aid}/matches", headers=scoped_token(["properties:read"]))
    assert m.status_code == 200
    assert [(x["name"], x["distance_miles"]) for x in m.json] == [("Near (fake)", 45.81), ("Mid (fake)", 108.17)]
    assert m.json[0]["price_per_acre"] == 24000.0
    assert client.patch(f"{API}/{aid}", json={"radius_miles": 50}, headers=token_for(member)).json["radius_miles"] == 50
    assert client.patch(f"{API}/{aid}", json={"radius_miles": -1}, headers=token_for(member)).status_code == 422
    assert [x["name"] for x in client.get(f"{API}/{aid}/matches", headers=token_for(viewer)).json] == ["Near (fake)"]
    theirs = ring_area(db, workspace_id=make_workspace("other-api").id, name="Theirs (fake)")
    assert client.get(f"{API}/{theirs.id}", headers=token_for(member)).status_code == 404
    assert [a["id"] for a in client.get(API, headers=token_for(viewer)).json] == [aid]
    assert client.delete(f"{API}/{aid}", headers=token_for(member)).status_code == 403
    assert client.delete(f"{API}/{aid}", headers=token_for(owner)).status_code == 204
    assert client.get(f"{API}/{aid}", headers=token_for(owner)).status_code == 404


def test_deleting_an_area_keeps_its_change_history(app, db):
    from platform_app.apps.realestate.models.change import Change
    area = ring_area(db)
    db.session.add(Property(name="In ring (fake)", latitude=38.4, longitude=-122.7, price=1.0, acreage=10.0,
                            workspace_id=area.workspace_id))
    db.session.commit()
    c = db.session.execute(db.select(Change).filter_by(kind="area_match")).scalar_one()
    db.session.delete(area)
    db.session.commit()
    db.session.refresh(c)
    assert c.watch_area_id is None and c.new_value == "Example 3 hour ring from SF (fake)"


def test_seed_adds_one_example_area_and_no_alerts(app, db):
    from platform_app.apps.realestate import seed
    from platform_app.apps.realestate.models.change import Change
    seed()
    db.session.commit()
    seed()
    db.session.commit()
    areas = db.session.execute(db.select(WatchArea)).scalars().all()
    assert [a.name for a in areas] == ["Example 3 hour ring from SF (fake)"]
    assert db.session.execute(db.select(db.func.count(Change.id)).where(Change.alert.is_(True))).scalar() == 0
    assert db.session.execute(db.select(db.func.count(Change.id)).filter_by(kind="created")).scalar() == 3


def test_admin_runs_the_same_area_checks(client, login, owner, db):
    # c7-lows: /admin create and edit go through check_area like the page and API
    import re
    login(owner)
    ws = _ws()

    def csrf(url):
        return re.search(r'name="csrf_token" type="hidden" value="([^"]+)"',
                         client.get(url).get_data(as_text=True)).group(1)

    def count():
        return db.session.execute(db.select(db.func.count(WatchArea.id))).scalar()

    new = "/admin/admin_re_watch_areas/new/"
    form = {"name": "Admin ring (fake)", "center_lat": "37.7749", "center_lon": "-122.4194",
            "radius_miles": "150", "workspace": str(ws), "enabled": "y"}
    for bad in ("-1", "501", "0", "nan"):
        r = client.post(new, data={**form, "radius_miles": bad, "csrf_token": csrf(new)}, follow_redirects=True)
        assert r.status_code == 200, bad
        # nan now stops at the admin Finite() validator (finite-parse), before check_area runs
        want = "must be a finite number" if bad == "nan" else "radius_miles must be"
        assert want in r.get_data(as_text=True), bad
        assert count() == 0, bad
    for bad in ({"center_lat": "95"}, {"max_price": "-1"}):
        r = client.post(new, data={**form, **bad, "csrf_token": csrf(new)}, follow_redirects=True)
        assert r.status_code == 200 and count() == 0, bad
    r = client.post(new, data={**form, "radius_miles": "500", "csrf_token": csrf(new)})
    assert r.status_code == 302
    area = db.session.execute(db.select(WatchArea)).scalar_one()
    assert (area.radius_miles, area.center_lat, area.workspace_id) == (500.0, 37.7749, ws)

    edit = f"/admin/admin_re_watch_areas/edit/?id={area.id}"
    for bad in ("-1", "501"):
        r = client.post(edit, data={**form, "radius_miles": bad, "csrf_token": csrf(edit)}, follow_redirects=True)
        assert r.status_code == 200 and "radius_miles must be" in r.get_data(as_text=True), bad
        db.session.expire_all()
        assert db.session.get(WatchArea, area.id).radius_miles == 500.0, bad
    r = client.post(edit, data={**form, "radius_miles": "40", "csrf_token": csrf(edit)})
    assert r.status_code == 302
    db.session.expire_all()
    assert db.session.get(WatchArea, area.id).radius_miles == 40.0
