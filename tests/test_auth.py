import re

from platform_app.core.models import User


def test_signup_creates_driver_and_logs_in(app, client, db):
    app.config["SIGNUP_MODE"] = "open"
    r = client.post("/signup", data={"email": "New@Test.local", "password": "longenough", "name": "New"})
    assert r.status_code == 302 and r.location.endswith("/dashboard")
    u = db.session.execute(db.select(User).filter_by(email="new@test.local")).scalar()
    assert u and u.role == "driver"  # legacy column, kept until stage 2
    assert [(m.workspace.slug, m.role) for m in u.memberships] == [("default", "viewer")]
    assert client.get("/dashboard").status_code == 200


def test_signup_validation(app, client, driver):
    app.config["SIGNUP_MODE"] = "open"
    assert client.post("/signup", data={"email": "x@y.z", "password": "short"}).status_code == 400
    assert client.post("/signup", data={"email": driver.email, "password": "longenough"}).status_code == 400


def test_login_logout(client, login, driver):
    assert client.post("/login", data={"email": driver.email, "password": "wrong"}).status_code == 401
    r = login(driver)
    assert r.status_code == 302
    assert client.get("/dashboard").status_code == 200
    client.post("/logout")
    assert client.get("/dashboard").status_code == 302


def test_login_next_redirect_is_safe(client, driver):
    r = client.post("/login?next=/team", data={"email": driver.email, "password": "password123"})
    assert r.location == "/team"
    client.post("/logout")
    r = client.post("/login?next=https://evil.example/x", data={"email": driver.email, "password": "password123"})
    assert r.location.endswith("/dashboard")


def test_inactive_user_cannot_login(client, db, driver):
    driver.active = False
    db.session.commit()
    assert client.post("/login", data={"email": driver.email, "password": "password123"}).status_code == 401


def test_password_reset_flow(client, db, driver, capsys):
    r = client.post("/forgot", data={"email": driver.email})
    assert r.status_code == 302
    out = capsys.readouterr().out
    link = re.search(r"(http://\S+/reset/\S+)", out).group(1)
    path = link.split("localhost", 1)[1]
    assert client.get(path).status_code == 200
    assert client.post(path, data={"password": "new-password-1", "confirm": "nope"}).status_code == 200
    r = client.post(path, data={"password": "new-password-1", "confirm": "new-password-1"})
    assert r.status_code == 302
    assert client.post("/login", data={"email": driver.email, "password": "new-password-1"}).status_code == 302
    # token is single-use
    assert client.get(path).status_code == 302


def test_forgot_unknown_email_does_not_leak(client, capsys):
    r = client.post("/forgot", data={"email": "nobody@test.local"})
    assert r.status_code == 302
    assert "reset" not in capsys.readouterr().out


def test_role_guard_pages(client, login, owner, staff, driver):
    assert client.get("/team").status_code == 302  # anonymous -> login
    login(driver)
    assert client.get("/team").status_code == 403
    client.post("/logout")
    login(staff)
    assert client.get("/team").status_code == 200


def test_csrf_enforced_when_enabled(app, client, driver):
    app.config["CSRF_ENABLED"] = True
    assert client.post("/login", data={"email": driver.email, "password": "password123"}).status_code == 400
    page = client.get("/login").data.decode()
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    r = client.post("/login", data={"email": driver.email, "password": "password123", "csrf_token": token})
    assert r.status_code == 302


def test_dashboard_token_generation(client, login, driver, db):
    login(driver)
    r = client.post("/dashboard/token", follow_redirects=True)
    token = re.search(r"(hdb_[\w-]+)", r.data.decode()).group(1)
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).json["email"] == driver.email
