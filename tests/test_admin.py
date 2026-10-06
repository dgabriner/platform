import csv
import io

from platform_app.apps.demo.models import Greeting


def test_admin_requires_login(client):
    r = client.get("/admin/")
    assert r.status_code == 302 and "/login" in r.location


def test_admin_forbidden_for_staff_and_driver(client, login, staff, driver):
    for user in (staff, driver):
        login(user)
        assert client.get("/admin/").status_code == 403
        assert client.get("/admin/admin_greetings/").status_code == 403
        client.post("/logout")


def test_admin_owner_access_search_filter(client, db, login, owner):
    db.session.add_all([Greeting(name="Ann", message="rye bread"), Greeting(name="Bo", message="baguette")])
    db.session.commit()
    login(owner)
    r = client.get("/admin/")
    assert r.status_code == 200 and b"greetings" in r.data
    r = client.get("/admin/admin_greetings/?search=rye")
    assert b"rye bread" in r.data and b"baguette" not in r.data
    r = client.get("/admin/admin_users/")
    assert r.status_code == 200 and owner.email.encode() in r.data and b"pbkdf2" not in r.data
    assert client.get("/admin/admin_greetings/?flt0_0=Bo").status_code == 200


def test_admin_csv_export(client, db, login, owner):
    db.session.add(Greeting(name="Csv", message="export me"))
    db.session.commit()
    login(owner)
    r = client.get("/admin/admin_greetings/export/csv/")
    assert r.status_code == 200 and "text/csv" in r.content_type
    rows = list(csv.reader(io.StringIO(r.data.decode())))
    assert rows[0][:3] == ["Id", "Name", "Message"] and any("export me" in row for row in rows)
    users_csv = client.get("/admin/admin_users/export/csv/").data.decode()
    assert "owner@test.local" in users_csv and "pbkdf2" not in users_csv and "scrypt" not in users_csv


def test_admin_create_user_with_csrf(client, db, login, owner):
    import re
    from platform_app.core.models import User
    login(owner)
    page = client.get("/admin/admin_users/new/").data.decode()
    token = re.search(r'id="csrf_token" name="csrf_token" type="hidden" value="([^"]+)"', page).group(1)
    r = client.post("/admin/admin_users/new/", data={"csrf_token": token, "email": "New@Staff.local",
                                                     "name": "New", "default_workspace_role": "member",
                                                     "active": "y", "new_password": "staffpass1"})
    assert r.status_code == 302
    u = db.session.execute(db.select(User).filter_by(email="new@staff.local")).scalar()
    assert u.workspace_role == "member" and u.check_password("staffpass1")
    # without CSRF the form is rejected (re-rendered, no new row)
    client.post("/admin/admin_users/new/", data={"email": "x@y.local", "default_workspace_role": "viewer",
                                                 "new_password": "abcdefgh1"})
    assert db.session.execute(db.select(User).filter_by(email="x@y.local")).scalar() is None
