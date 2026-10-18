"""Account settings: profile, password, timezone, and per-app nav toggles."""
from click.testing import CliRunner

from platform_app.core.models import User


def test_settings_requires_login(client):
    r = client.get("/settings")
    assert r.status_code == 302 and "/login" in r.location


def test_profile_timezone_and_name(client, login, member):
    login(member)
    r = client.post("/settings", data={
        "form": "profile", "name": "Pat", "email": member.email, "timezone": "UTC"})
    assert r.status_code == 302
    page = client.get("/dashboard").data.decode()
    assert "Pat" in page and "UTC" in page
    again = client.get("/settings").data.decode()
    assert 'value="UTC"' in again
    bad = client.post("/settings", data={
        "form": "profile", "name": "Pat", "email": member.email, "timezone": "Not/AZone"})
    assert bad.status_code == 400 and b"IANA" in bad.data


def test_email_change_requires_current_password(client, db, login, member, make_user):
    make_user("taken@test.local", "viewer")
    login(member)
    missing = client.post("/settings", data={
        "form": "profile", "name": "Pat", "email": "pat@test.local", "timezone": ""})
    assert missing.status_code == 400
    assert db.session.get(User, member.id).email == member.email
    taken = client.post("/settings", data={
        "form": "profile", "name": "Pat", "email": "taken@test.local",
        "timezone": "", "current_password": "password123"})
    assert taken.status_code == 400
    ok = client.post("/settings", data={
        "form": "profile", "name": "Pat", "email": "pat@test.local",
        "timezone": "", "current_password": "password123"})
    assert ok.status_code == 302
    assert db.session.get(User, member.id).email == "pat@test.local"


def test_password_change_signs_out_other_sessions(app, member):
    first = app.test_client()
    second = app.test_client()
    for client in (first, second):
        assert client.post("/login", data={"email": member.email, "password": "password123"}).status_code == 302
        assert client.get("/settings").status_code == 200
    changed = first.post("/settings", data={
        "form": "password", "current_password": "password123",
        "new_password": "brand-new-pass", "confirm": "brand-new-pass"})
    assert changed.status_code == 302
    assert first.get("/settings").status_code == 200
    assert second.get("/dashboard").status_code == 302
    assert first.post("/logout").status_code == 302
    assert first.post("/login", data={"email": member.email, "password": "password123"}).status_code == 401
    assert first.post("/login", data={"email": member.email, "password": "brand-new-pass"}).status_code == 302


def test_password_change_rejects_a_mismatch(client, login, member):
    login(member)
    r = client.post("/settings", data={
        "form": "password", "current_password": "wrong",
        "new_password": "brand-new-pass", "confirm": "brand-new-pass"})
    assert r.status_code == 400
    short = client.post("/settings", data={
        "form": "password", "current_password": "password123",
        "new_password": "short", "confirm": "short"})
    assert short.status_code == 400


def test_hiding_an_app_removes_it_from_nav_and_dashboard(client, login, member):
    login(member)
    before = client.get("/dashboard").data.decode()
    assert "Greetings" in before and "Your greetings" in before
    r = client.post("/settings", data={"form": "apps", "show_app": ["commodities"]})
    assert r.status_code == 302
    after = client.get("/dashboard").data.decode()
    assert "Greetings" not in after
    assert "Your greetings" not in after
    assert "Commodities" in after
    # the app is still there if you open it directly
    assert client.get("/").status_code == 200


def test_set_password_command_does_not_echo_the_password(app, db, member):
    runner = CliRunner()
    result = runner.invoke(app.cli, ["set-password", member.email, "--password", "console-pass-9"])
    assert result.exit_code == 0, result.output
    assert "console-pass-9" not in result.output
    db.session.refresh(member)
    assert member.check_password("console-pass-9")
    assert int(member.auth_rev) == 1
