"""SIGNUP_MODE (invite by default) and single-use workspace invites."""
import re
import secrets
from datetime import timedelta

import pytest

from platform_app import create_app
from platform_app.core.invites import InviteError, create_invite, parse_duration
from platform_app.core.models import Membership, User, Workspace
from platform_app.core.models.invite import Invite, hash_invite_token
from platform_app.core.utils import utcnow
from platform_app.core.workspaces import set_membership


def _users(db):
    return db.session.execute(db.select(db.func.count(User.id))).scalar()


def _ws(db, slug="default"):
    return db.session.execute(db.select(Workspace).filter_by(slug=slug)).scalar_one()


def _accept(client, token, email="new@test.local", password="longenough", name="New"):
    return client.post(f"/invite/{token}", data={"email": email, "password": password, "name": name})


# --- SIGNUP_MODE --------------------------------------------------------------------------
def test_signup_mode_defaults_to_invite_everywhere(monkeypatch):
    import importlib

    from platform_app.core import config
    monkeypatch.delenv("SIGNUP_MODE", raising=False)
    config = importlib.reload(config)  # class attributes read the environment at import
    for name in ("development", "testing", "staging", "production"):
        assert config.get_config(name).SIGNUP_MODE == "invite"
    monkeypatch.setenv("SIGNUP_MODE", "sometimes")
    with pytest.raises(RuntimeError, match="SIGNUP_MODE"):
        create_app("testing")


def test_signup_refused_in_invite_mode(app, client, db, owner):
    assert app.config["SIGNUP_MODE"] == "invite"
    before = _users(db)
    assert client.get("/signup").status_code == 404
    assert client.post("/signup", data={"email": "x@test.local", "password": "longenough"}).status_code == 404
    assert _users(db) == before
    assert db.session.execute(db.select(User).filter_by(email="x@test.local")).scalar() is None
    for page in ("/", "/login"):
        html = client.get(page).data.decode()
        assert 'href="/signup"' not in html and "Sign up" not in html


def test_signup_still_works_when_open(app, client, db):
    app.config["SIGNUP_MODE"] = "open"
    assert 'href="/signup"' in client.get("/login").data.decode()
    assert 'href="/signup"' in client.get("/").data.decode()
    r = client.post("/signup", data={"email": "open@test.local", "password": "longenough"})
    assert r.status_code == 302
    u = db.session.execute(db.select(User).filter_by(email="open@test.local")).scalar_one()
    assert [(m.workspace.slug, m.role) for m in u.memberships] == [("default", "viewer")]


# --- invites ------------------------------------------------------------------------------
def test_invite_works_once_then_fails(client, db, owner):
    inv, token = create_invite(_ws(db), "member", owner)
    db.session.commit()
    assert client.get(f"/invite/{token}").status_code == 200
    r = _accept(client, token)
    assert r.status_code == 302 and r.location.endswith("/dashboard")
    assert client.get("/dashboard").status_code == 200  # signed in as the new user
    client.post("/logout")
    before = _users(db)
    assert client.get(f"/invite/{token}").status_code == 410
    assert _accept(client, token, email="second@test.local").status_code == 410
    assert _users(db) == before
    db.session.refresh(inv)
    assert inv.used_at is not None and inv.used_by.email == "new@test.local" and inv.status == "used"


def test_invite_assigns_workspace_and_role(client, db, owner, make_workspace):
    field = make_workspace("field-team")
    set_membership(owner, field, "owner")
    db.session.commit()
    inv, token = create_invite(field, "admin", owner, email="Lead@Test.local")
    db.session.commit()
    # the email is fixed by the invite; whatever the form sends is ignored
    assert _accept(client, token, email="someone-else@test.local").status_code == 302
    u = db.session.execute(db.select(User).filter_by(email="lead@test.local")).scalar_one()
    assert [(m.workspace.slug, m.role) for m in u.memberships] == [("field-team", "admin")]
    assert u.has_role("admin")


def test_expired_invite_is_refused(client, db, owner):
    inv, token = create_invite(_ws(db), "viewer", owner)
    inv.expires_at = utcnow() - timedelta(seconds=1)
    db.session.commit()
    before = _users(db)
    assert client.get(f"/invite/{token}").status_code == 410
    assert _accept(client, token).status_code == 410
    assert _users(db) == before and inv.used_at is None


def test_revoked_and_unknown_invites_are_refused(client, db, owner):
    inv, token = create_invite(_ws(db), "viewer", owner)
    inv.revoked_at = utcnow()
    db.session.commit()
    assert _accept(client, token).status_code == 410
    assert client.get("/invite/not-a-real-token").status_code == 404
    assert _users(db) == 1


def test_signed_in_user_accepts_into_another_workspace(client, db, login, owner, viewer, make_workspace):
    field = make_workspace("field-team")
    set_membership(owner, field, "owner")
    db.session.commit()
    _, token = create_invite(field, "member", owner)
    db.session.commit()
    login(viewer)
    assert client.post(f"/invite/{token}").status_code == 302
    roles = {m.workspace.slug: m.role for m in db.session.execute(
        db.select(Membership).filter_by(user_id=viewer.id)).scalars()}
    assert roles == {"default": "viewer", "field-team": "member"}


def test_invite_for_one_email_refuses_another_signed_in_user(client, db, login, owner, viewer):
    _, token = create_invite(_ws(db), "admin", owner, email="boss@test.local")
    db.session.commit()
    login(viewer)
    assert client.post(f"/invite/{token}").status_code == 403
    assert viewer.has_role("viewer") and not viewer.has_role("member")


def test_only_owners_create_invites_and_only_hash_is_stored(db, owner, member):
    with pytest.raises(InviteError, match="Only owners"):
        create_invite(_ws(db), "viewer", member)
    with pytest.raises(InviteError, match="Role"):
        create_invite(_ws(db), "superuser", owner)
    inv, token = create_invite(_ws(db), "viewer", owner)
    db.session.commit()
    assert inv.token_hash == hash_invite_token(token) and token not in inv.token_hash
    assert inv.prefix == token[:8] and len(token) >= 40
    assert parse_duration("48h") == timedelta(hours=48)
    for bad in ("0d", "31d", "soon", ""):
        with pytest.raises(InviteError):
            parse_duration(bad)


def test_cli_invites_create_list_revoke(app, client, db, owner):
    run = app.test_cli_runner().invoke
    r = run(args=["invites", "create", "--workspace", "default", "--role", "member", "--expires", "2d",
                  "--created-by", owner.email, "--base-url", "https://example.test"])
    assert r.exit_code == 0, r.output
    token = re.search(r"https://example.test/invite/(\S+)", r.output).group(1)
    inv = Invite.find(token)
    assert inv.role == "member" and inv.created_by_id == owner.id
    listed = run(args=["invites", "list"]).output
    assert inv.prefix in listed and token not in listed
    assert run(args=["invites", "revoke", str(inv.id)]).exit_code == 0
    assert _accept(client, token).status_code == 410
    assert "revoked" in run(args=["invites", "list", "--all"]).output
    bad = run(args=["invites", "create", "--workspace", "default", "--created-by", "nobody@test.local"])
    assert bad.exit_code != 0


def _csrf(client, url):
    page = client.get(url).data.decode()
    return re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', page).group(1)


def test_admin_creates_invite_shows_link_once_and_revokes(client, db, login, owner):
    login(owner)
    assert b"New invite" in client.get("/admin/admin_invites/").data
    url = "/admin/admin_invites/new-invite/"
    assert client.post(url, data={"workspace": str(_ws(db).id), "role": "member"}).status_code == 400  # no CSRF
    r = client.post(url, data={"csrf_token": _csrf(client, url), "workspace": str(_ws(db).id), "role": "member",
                               "expires": "3d"})
    assert r.status_code == 201 and r.headers["Cache-Control"] == "no-store"
    token = re.search(r"/invite/([A-Za-z0-9_-]+)", r.data.decode()).group(1)
    inv = Invite.find(token)
    assert inv.role == "member" and inv.created_by_id == owner.id
    listing = client.get("/admin/admin_invites/").data.decode()
    assert inv.prefix in listing and token not in listing
    assert token not in client.get("/admin/admin_invites/export/csv/").data.decode()
    list_page = client.get("/admin/admin_invites/").data.decode()
    csrf = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', list_page).group(1)
    client.post("/admin/admin_invites/action/", data={"action": "revoke", "rowid": [str(inv.id)],
                                                      "csrf_token": csrf})
    db.session.refresh(inv)
    assert inv.status == "revoked"


def test_admin_invites_are_owner_only(client, login, member):
    login(member)
    assert client.get("/admin/admin_invites/").status_code == 403
    assert client.get("/admin/admin_invites/new-invite/").status_code == 403


def test_invites_cannot_grant_owner(db, owner, client, login):
    with pytest.raises(InviteError, match="cannot grant the owner role"):
        create_invite(_ws(db), "owner", owner)
    run = client.application.test_cli_runner().invoke
    bad = run(args=["invites", "create", "--workspace", "default", "--role", "owner",
                    "--created-by", owner.email])
    assert bad.exit_code != 0
    assert "Invalid value" in bad.output or "owner" in bad.output.lower()
    login(owner)
    url = "/admin/admin_invites/new-invite/"
    page = client.get(url).data.decode()
    assert 'value="owner"' not in page
    assert 'value="admin"' in page and 'value="viewer"' in page
    csrf = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', page).group(1)
    r = client.post(url, data={"csrf_token": csrf, "workspace": str(_ws(db).id), "role": "owner",
                               "expires": "3d"})
    assert r.status_code == 400
    assert b"cannot grant the owner role" in r.data
    assert db.session.execute(db.select(db.func.count(Invite.id))).scalar() == 0


def test_accepting_invite_never_lowers_an_existing_role(client, db, login, owner, make_user, make_workspace):
    field = make_workspace("promo")
    set_membership(owner, field, "owner")
    db.session.commit()
    lead = make_user("lead@test.local", "admin", workspace=field)
    _, token = create_invite(field, "viewer", owner)
    db.session.commit()
    login(lead)
    assert client.post(f"/invite/{token}").status_code == 302
    roles = {m.workspace.slug: m.role for m in db.session.execute(
        db.select(Membership).filter_by(user_id=lead.id)).scalars()}
    assert roles["promo"] == "admin"  # viewer invite must not demote admin


def test_consume_invite_refuses_legacy_owner_role(client, db, owner):
    """Invites stored with role=owner (pre no-owner rule) cannot grant owner on accept."""
    from platform_app.core.invites import consume_invite, usable_invite
    from platform_app.core.models.invite import INVITE_PREFIX_LEN
    token = secrets.token_urlsafe(32)
    inv = Invite(
        token_hash=hash_invite_token(token), prefix=token[:INVITE_PREFIX_LEN],
        workspace=_ws(db), role="owner", created_by=owner, expires_at=utcnow() + timedelta(days=7))
    db.session.add(inv)
    db.session.commit()
    found, problem = usable_invite(token)
    assert found is inv and problem == "owner_role"
    r = client.get(f"/invite/{token}")
    assert r.status_code == 403
    assert b"would grant owner" in r.data
    with pytest.raises(InviteError, match="would grant owner"):
        consume_invite(inv, owner)
    r = _accept(client, token, email="legacy-owner@test.local")
    assert r.status_code == 403
    assert b"would grant owner" in r.data
    assert db.session.execute(db.select(User).filter_by(email="legacy-owner@test.local")).scalar() is None
    assert inv.used_at is None
