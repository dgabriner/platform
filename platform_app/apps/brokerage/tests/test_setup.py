"""Manager Mode setup from the browser: platform owner only, and it creates a SEPARATE phone-only
manager account (test-change, security review finding 1: a PIN must never open the owner's account)."""
from platform_app.apps.brokerage import access, services
from platform_app.apps.brokerage.models.member import Member
from platform_app.core.extensions import db

FORM = {"name": "Owner Person", "phone": "(415) 555-0177", "company": "", "role": "broker",
        "pin": "9741", "confirm": "9741"}


def test_signed_out_goes_to_core_login(client):
    r = client.get("/brokerage/setup")
    assert r.status_code == 302 and "/login" in r.headers["Location"] and "/brokerage/login" not in r.headers["Location"]


def test_only_the_platform_owner(client, login, member, viewer):
    login(member)
    assert client.get("/brokerage/setup").status_code == 403
    assert client.post("/brokerage/setup", data=FORM).status_code == 403
    assert db.session.execute(db.select(db.func.count()).select_from(Member)).scalar() == 0


def test_owner_creates_a_separate_manager_account(client, login, owner):
    login(owner)
    page = client.get("/brokerage/setup")
    assert page.status_code == 200 and 'name="csrf_token"' in page.data.decode()
    r = client.post("/brokerage/setup", data=FORM)
    assert r.status_code == 302 and r.headers["Location"].endswith("/brokerage/manager")
    m = services.find_member_by_phone("+14155550177")
    assert m.user_id != owner.id and m.is_manager and m.role == "broker" and access.check_pin(m, "9741")
    assert not access.has_core_rights(m.user)
    assert client.get("/brokerage/manager").status_code == 200   # the browser is now the manager
    assert client.get("/admin/").status_code in (302, 401, 403)  # and has no platform rights
    client.post("/brokerage/logout")
    r = client.post("/brokerage/login", data={"phone": "415-555-0177", "pin": "9741"})
    assert r.status_code == 302 and client.get("/brokerage/manager").status_code == 200
    assert client.get("/admin/").status_code in (302, 401, 403)


def test_get_never_changes_anything(client, login, owner):
    login(owner)
    client.get("/brokerage/setup")
    assert db.session.execute(db.select(db.func.count()).select_from(Member)).scalar() == 0


def test_bad_input_creates_nothing(client, login, owner, brk):
    login(owner)
    for bad in ({"pin": "1234", "confirm": "1234"}, {"confirm": "9742"}, {"phone": "nope"}, {"role": "manager"},
                {"name": ""}):
        r = client.post("/brokerage/setup", data=dict(FORM, **bad))
        assert r.status_code == 400
    taken = brk.member("buyer")
    r = client.post("/brokerage/setup", data=dict(FORM, phone=access.format_phone(taken.phone_e164)))
    assert r.status_code == 400 and "already has an account" in r.data.decode()
    assert services.find_member_by_phone("+14155550177") is None


def test_pin_never_opens_an_account_with_platform_rights(client, owner, brk):
    """Even if a member row points at the owner's user (an old database), the PIN is refused and no
    manager action can touch it."""
    from platform_app.apps.brokerage.models.member import Member as M
    m = M(workspace_id=access.workspace(create=True).id, user_id=owner.id, phone_e164="+14155550179",
          pin_hash=access.hash_pin("9741"), display_name="Owner", handle="ZZZZ", role="broker", is_manager=True)
    db.session.add(m)
    db.session.commit()
    r = client.post("/brokerage/login", data={"phone": "415-555-0179", "pin": "9741"})
    assert r.status_code == 401
    mgr = brk.manager()
    brk.login(client, mgr)
    assert client.post(f"/brokerage/manager/members/{m.id}/pin_reset").status_code == 404
    assert client.post(f"/brokerage/manager/members/{m.id}/disable").status_code == 404


def test_members_only_page_offers_setup_to_the_owner_only(client, login, owner, viewer):
    login(viewer)
    assert "Set up Manager Mode" not in client.get("/brokerage/deals").data.decode()
    client.post("/logout")
    login(owner)
    assert "Set up Manager Mode" in client.get("/brokerage/").data.decode()
