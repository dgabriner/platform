"""Manager Mode setup from the browser: platform owner only, attaches phone and PIN to that account."""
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


def test_owner_becomes_manager_on_the_same_account(client, login, owner):
    login(owner)
    page = client.get("/brokerage/setup")
    assert page.status_code == 200 and 'name="csrf_token"' in page.data.decode()
    r = client.post("/brokerage/setup", data=FORM)
    assert r.status_code == 302 and r.headers["Location"].endswith("/brokerage/manager")
    m = services.find_member_by_phone("+14155550177")
    assert m.user_id == owner.id and m.is_manager and m.role == "broker" and access.check_pin(m, "9741")
    assert client.get("/brokerage/manager").status_code == 200
    client.post("/logout")
    r = client.post("/brokerage/login", data={"phone": "415-555-0177", "pin": "9741"})
    assert r.status_code == 302
    assert client.get("/brokerage/manager").status_code == 200


def test_bad_input_creates_nothing(client, login, owner, brk):
    login(owner)
    for bad in ({"pin": "1234", "confirm": "1234"}, {"confirm": "9742"}, {"phone": "nope"}, {"role": "manager"},
                {"name": ""}):
        r = client.post("/brokerage/setup", data=dict(FORM, **bad))
        assert r.status_code == 400
    taken = brk.member("buyer")
    r = client.post("/brokerage/setup", data=dict(FORM, phone=access.format_phone(taken.phone_e164)))
    assert r.status_code == 400 and "already has an account" in r.data.decode()
    assert db.session.execute(db.select(Member).filter_by(user_id=owner.id)).scalar() is None


def test_owner_already_a_member_is_promoted(client, login, owner):
    services.create_member(phone="4155550178", pin="2468", name="Owner", role="seller", user=owner)
    db.session.commit()
    login(owner)
    r = client.get("/brokerage/setup")
    assert r.status_code == 302 and r.headers["Location"].endswith("/brokerage/manager")
    assert services.find_member_by_phone("+14155550178").is_manager


def test_members_only_page_offers_setup_to_the_owner_only(client, login, owner, viewer):
    login(viewer)
    assert "Set up Manager Mode" not in client.get("/brokerage/deals").data.decode()
    client.post("/logout")
    login(owner)
    assert "Set up Manager Mode" in client.get("/brokerage/").data.decode()
