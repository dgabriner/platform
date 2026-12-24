"""Auth slice: sign in with phone and PIN, sign out, join from an invite (QR), PIN reset link, Me."""
import datetime as dt
import itertools
import re
from urllib.parse import parse_qs, urlparse

import pytest

from platform_app.apps.brokerage import access, services
from platform_app.apps.brokerage.models.listing import Share
from platform_app.apps.brokerage.models.member import Member
from platform_app.apps.brokerage.views import auth as auth_view
from platform_app.core.auth import rate_limit
from platform_app.core.extensions import db
from platform_app.core.models import User
from platform_app.core.models.workspace import Membership
from platform_app.core.utils import utcnow

LOGIN = "/brokerage/login"
LOGOUT = "/brokerage/logout"
ME = "/brokerage/me"
HOME = "/brokerage/"
GENERIC = ("That phone and PIN do not match, or the account is paused after too many tries. "
           "Wait 15 minutes or ask a manager.")
CLOSED = "This invite link no longer works. Ask your broker or manager for a new one."
NEW_PIN = "1357"

_ips = itertools.count(1)


@pytest.fixture(autouse=True)
def _fresh_limiter():
    """The core limiter is module state: start and end every test with empty buckets."""
    rate_limit.reset_password_failures()
    yield
    rate_limit.reset_password_failures()


def fresh_ip() -> str:
    n = next(_ips)
    return f"10.9.{n // 250}.{n % 250 + 1}"


def post_login(client, phone, pin, *, ip=None, remember=True, next_=None):
    data = {"phone": phone, "pin": pin}
    if remember:
        data["remember"] = "1"
    return client.post(LOGIN, data=data, query_string={"next": next_} if next_ else None,
                       environ_base={"REMOTE_ADDR": ip or "10.0.0.1"})


def signed_in(client) -> bool:
    return client.get(ME).status_code == 200


def count(model) -> int:
    return db.session.execute(db.select(db.func.count()).select_from(model)).scalar()


def html_of(r) -> str:
    return r.data.decode()


def assert_no_inline_script(html):
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)
    assert not re.search(r"\son[a-z]+\s*=", html)


def join_data(phone, **kw):
    data = {"name": "Jo Newcomer", "phone": phone, "pin": "4826", "confirm": "4826", "company": "Newco",
            "role": "buyer", "agree": "1"}
    data.update(kw)
    return {k: v for k, v in data.items() if v is not None}


# --- sign in ---------------------------------------------------------------------------------
def test_login_page_signed_out(client):
    r = client.get(LOGIN)
    html = html_of(r)
    assert r.status_code == 200
    assert 'type="tel"' in html and 'inputmode="tel"' in html and 'inputmode="numeric"' in html
    assert re.search(r'name="remember" value="1" checked', html)
    assert "Keep me signed in on this phone" in html and 'name="csrf_token"' in html
    assert GENERIC not in html
    assert_no_inline_script(html)


def test_login_success_with_formatted_phone(client, brk):
    m = brk.member("seller")
    m.failed_pins = 3
    db.session.commit()
    r = post_login(client, access.format_phone(m.phone_e164), brk.PIN)
    assert r.status_code == 302 and r.headers["Location"].endswith(HOME)
    db.session.refresh(m)
    assert m.failed_pins == 0 and m.last_login_at is not None
    assert signed_in(client)
    with client.session_transaction() as s:
        assert s["workspace_id"] == m.workspace_id


def test_signed_in_member_is_sent_home(client, brk):
    m = brk.member()
    brk.login(client, m)
    r = client.get(LOGIN)
    assert r.status_code == 302 and r.headers["Location"].endswith(HOME)


def test_remember_checkbox_controls_the_cookie(app, brk):
    m = brk.member()
    on = post_login(app.test_client(), m.phone_e164, brk.PIN, remember=True)
    off = post_login(app.test_client(), m.phone_e164, brk.PIN, remember=False)
    assert any(c.startswith("remember_token=") for c in on.headers.getlist("Set-Cookie"))
    assert not any(c.startswith("remember_token=") for c in off.headers.getlist("Set-Cookie"))


def test_failed_login_keeps_phone_and_remember_choice(client, brk):
    m = brk.member()
    r = post_login(client, access.format_phone(m.phone_e164), "9999", remember=False)
    html = html_of(r)
    assert r.status_code == 401 and GENERIC in html
    assert f'value="{access.format_phone(m.phone_e164)}"' in html
    assert not re.search(r'name="remember" value="1" checked', html)
    assert 'value="9999"' not in html


def test_generic_error_is_identical_for_every_failure(client, brk):
    wrong = brk.member()
    disabled = brk.member(status="disabled")
    soft = brk.member()
    soft.locked_until = utcnow() + dt.timedelta(minutes=10)
    hard = brk.member()
    hard.hard_locked = True
    inactive_user = brk.member()
    inactive_user.user.active = False
    db.session.commit()
    cases = [
        (access.format_phone(wrong.phone_e164), "9999"),           # wrong PIN
        (access.format_phone(disabled.phone_e164), brk.PIN),       # disabled, right PIN
        (access.format_phone(soft.phone_e164), brk.PIN),           # soft locked, right PIN
        (access.format_phone(hard.phone_e164), brk.PIN),           # hard locked, right PIN
        (access.format_phone(inactive_user.phone_e164), brk.PIN),  # core user switched off
        ("(808) 555-0199", brk.PIN),                               # unknown phone
        ("555-0100", brk.PIN),                                     # not a phone number at all
    ]
    bodies = set()
    for phone, pin in cases:
        r = post_login(client, phone, pin, ip=fresh_ip())
        assert r.status_code == 401, phone
        html = html_of(r)
        assert GENERIC in html
        bodies.add(html.replace(phone, "PHONE"))
    assert len(bodies) == 1  # nothing else on the page tells the cases apart


def test_unknown_phone_still_spends_a_hash_check(client, brk, monkeypatch):
    calls = []
    real = access.check_pin

    def spy(member, pin):
        calls.append(member)
        return real(member, pin)

    monkeypatch.setattr(access, "check_pin", spy)
    r = post_login(client, "(808) 555-0198", brk.PIN)
    assert r.status_code == 401 and len(calls) == 1
    assert not isinstance(calls[0], Member) and calls[0].pin_hash.startswith("scrypt:")


def test_lockout_soft_after_five_then_hard_after_ten(client, brk, monkeypatch):
    m = brk.member()
    for _ in range(4):
        assert post_login(client, m.phone_e164, "9999", ip=fresh_ip()).status_code == 401
    db.session.refresh(m)
    assert m.failed_pins == 4 and services.lock_state(m) is None
    assert post_login(client, m.phone_e164, "9999", ip=fresh_ip()).status_code == 401
    db.session.refresh(m)
    assert m.failed_pins == 5 and services.lock_state(m) == "soft"
    locked_until = m.locked_until

    # The right PIN does not open a locked account, is not checked and is not counted.
    checked = []
    real = access.check_pin
    monkeypatch.setattr(access, "check_pin", lambda who, pin: checked.append(who) or real(who, pin))
    r = post_login(client, m.phone_e164, brk.PIN, ip=fresh_ip())
    assert r.status_code == 401 and GENERIC in html_of(r) and not signed_in(client)
    db.session.refresh(m)
    assert m.failed_pins == 5 and m.locked_until == locked_until and services.lock_state(m) == "soft"
    assert checked and all(not isinstance(who, Member) for who in checked)
    monkeypatch.setattr(access, "check_pin", real)

    # 15 minutes later five more wrong PINs lock the account until a manager unlocks it.
    m.locked_until = utcnow() - dt.timedelta(seconds=1)
    db.session.commit()
    for _ in range(5):
        assert post_login(client, m.phone_e164, "9999", ip=fresh_ip()).status_code == 401
    db.session.refresh(m)
    assert m.failed_pins == 10 and m.hard_locked
    m.locked_until = None
    db.session.commit()
    assert services.lock_state(m, utcnow() + dt.timedelta(days=30)) == "hard"
    assert post_login(client, m.phone_e164, brk.PIN, ip=fresh_ip()).status_code == 401
    db.session.refresh(m)
    assert m.hard_locked and m.failed_pins == 10

    services.unlock(m)  # what a manager does
    db.session.commit()
    assert post_login(client, m.phone_e164, brk.PIN, ip=fresh_ip()).status_code == 302
    assert signed_in(client)


def test_rate_limiter_answers_429_with_the_same_text(app, brk):
    m = brk.member()
    client = app.test_client()
    for _ in range(5):
        assert post_login(client, "(808) 555-0197", "9999", ip="10.1.1.1").status_code == 401
    r = post_login(client, "(808) 555-0197", "9999", ip="10.1.1.1")
    assert r.status_code == 429 and GENERIC in html_of(r)
    # Keyed by phone and address: another address is not limited, nor is another phone.
    assert post_login(client, "(808) 555-0197", "9999", ip="10.1.1.2").status_code == 401
    assert post_login(client, m.phone_e164, brk.PIN, ip="10.1.1.1").status_code == 302


def test_rate_limiter_blocks_a_spray_from_one_address(app, brk):
    m = brk.member()
    client = app.test_client()
    for n in range(20):
        assert post_login(client, f"(312) 555-01{n:02d}", "9999", ip="10.2.2.2").status_code == 401
    r = post_login(client, m.phone_e164, brk.PIN, ip="10.2.2.2")
    assert r.status_code == 429 and GENERIC in html_of(r) and not signed_in(client)
    db.session.refresh(m)
    assert m.failed_pins == 0  # a limited request never reaches the account


def test_success_clears_the_limiter_bucket(app, brk):
    m = brk.member()
    client = app.test_client()
    for _ in range(4):
        assert post_login(client, m.phone_e164, "9999", ip="10.3.3.3").status_code == 401
    assert post_login(client, m.phone_e164, brk.PIN, ip="10.3.3.3").status_code == 302
    client.post(LOGOUT)
    for _ in range(4):
        assert post_login(client, m.phone_e164, "9999", ip="10.3.3.3").status_code == 401
    db.session.refresh(m)
    assert m.failed_pins == 4 and services.lock_state(m) is None


@pytest.mark.parametrize("nxt", ["/brokerage/deals?region=ERCOT", "/brokerage/me", "/homebase"])
def test_login_follows_a_safe_next(client, brk, nxt):
    m = brk.member()
    r = post_login(client, m.phone_e164, brk.PIN, next_=nxt)
    assert r.status_code == 302 and r.headers["Location"].endswith(nxt)


@pytest.mark.parametrize("nxt", ["//evil.example/x", "https://evil.example/x", "/\\evil.example", "\\\\evil.example",
                                 "javascript:alert(1)", "evil.example", "/brokerage//evil.example",
                                 "/\t/evil.example", "/ /evil.example", "http:/evil.example", "/x" + "a" * 600])
def test_login_ignores_an_unsafe_next(client, brk, nxt):
    m = brk.member()
    r = post_login(client, m.phone_e164, brk.PIN, next_=nxt)
    assert r.status_code == 302
    location = r.headers["Location"]
    assert location.endswith(HOME) and "evil" not in location


def test_gate_next_round_trip(client, brk):
    m = brk.member()
    r = client.get(ME)
    location = urlparse(r.headers["Location"])
    assert r.status_code == 302 and location.path == LOGIN
    assert parse_qs(location.query) == {"next": ["/brokerage/me"]}
    page = html_of(client.get(LOGIN, query_string={"next": "/brokerage/me"}))
    action = urlparse(re.search(r'<form class="brk-form" method="post" action="([^"]+)"', page).group(1))
    assert action.path == LOGIN and parse_qs(action.query) == {"next": ["/brokerage/me"]}
    bad = html_of(client.get(LOGIN, query_string={"next": "//evil.example"}))
    assert "evil" not in bad and f'action="{LOGIN}"' in bad
    r = post_login(client, m.phone_e164, brk.PIN, next_="/brokerage/me")
    assert r.headers["Location"].endswith("/brokerage/me")


# --- sign out --------------------------------------------------------------------------------
def test_logout_signs_out_and_flashes(client, brk):
    m = brk.member()
    post_login(client, m.phone_e164, brk.PIN)
    assert signed_in(client)
    assert client.get(LOGOUT).status_code == 405  # POST only
    r = client.post(LOGOUT)
    assert r.status_code == 302 and r.headers["Location"].endswith(LOGIN)
    with client.session_transaction() as s:
        assert "workspace_id" not in s
    assert "Signed out." in html_of(client.get(LOGIN))
    assert not signed_in(client)


# --- join from an invite ---------------------------------------------------------------------
def test_join_page_shows_inviter_label_and_role_choice(client, brk):
    mgr = brk.manager(name="Dana Inviter", company="Secret Holdings")
    _, token = brk.invite(mgr, role="", label="Expo booth", max_uses=25)
    r = client.get(f"/brokerage/join/{token}")
    html = html_of(r)
    assert r.status_code == 200
    assert r.headers["Referrer-Policy"] == "no-referrer" and r.headers["Cache-Control"] == "no-store"
    assert "Invited by" in html and "Dana Inviter" in html and "Expo booth" in html
    for role in ("seller", "buyer", "broker"):
        assert f'name="role" value="{role}"' in html
    assert "I will keep deal information I see here confidential" in html
    assert re.search(r'name="agree" value="1" required', html)
    # Only the inviter's name: never their phone or company.
    digits = mgr.phone_e164[2:]
    assert "Secret Holdings" not in html and digits not in html and digits[-4:] not in html
    assert_no_inline_script(html)


def test_join_with_chosen_role_creates_member_user_and_membership(client, brk):
    mgr = brk.manager()
    inv, token = brk.invite(mgr, role="", label="Expo", max_uses=25)
    users_before = count(User)
    phone = brk.phone()
    r = client.post(f"/brokerage/join/{token}", data=join_data(access.format_phone(phone), role="broker",
                                                                is_manager="1"))
    assert r.status_code == 302 and r.headers["Location"].endswith(HOME)
    assert r.headers["Referrer-Policy"] == "no-referrer"
    m = services.find_member_by_phone(phone)
    assert m.role == "broker" and not m.is_manager and m.display_name == "Jo Newcomer" and m.company == "Newco"
    assert m.invite_id == inv.id and m.invited_by_id == mgr.id and access.check_pin(m, "4826")
    assert count(User) == users_before + 1
    mem = db.session.execute(db.select(Membership).filter_by(user_id=m.user_id)).scalar()
    assert mem.workspace_id == access.workspace_id() and mem.role == "viewer"
    db.session.refresh(inv)
    assert inv.uses == 1
    page = html_of(client.get(HOME))
    assert f"Welcome! You are Broker {m.handle} to everyone else." in page
    assert signed_in(client)


def test_join_with_preset_role_ignores_posted_role(client, brk):
    _, token = brk.invite(brk.manager(), role="buyer", max_uses=5)
    html = html_of(client.get(f"/brokerage/join/{token}"))
    assert 'name="role"' not in html and "You join as a" in html and "Buyer" in html
    phone = brk.phone()
    r = client.post(f"/brokerage/join/{token}", data=join_data(phone, role="seller"))
    assert r.status_code == 302
    assert services.find_member_by_phone(phone).role == "buyer"


@pytest.mark.parametrize("change, problem", [
    (dict(role=None), "Pick seller, buyer or broker."),
    (dict(role="manager"), "Pick seller, buyer or broker."),
    (dict(agree=None), "keep deal information confidential"),
    (dict(pin="1234", confirm="1234"), "too easy to guess"),
    (dict(pin="1111", confirm="1111"), "too easy to guess"),
    (dict(pin="48", confirm="48"), "4 to 6 digits"),
    (dict(confirm="4827"), "do not match"),
    (dict(phone="555-0100"), "valid mobile number"),
    (dict(name="  "), "Enter your name"),
    (dict(name="x" * 121), "Enter your name"),
    (dict(company="c" * 161), "up to 160 characters"),
])
def test_join_refusals_create_nothing(client, brk, change, problem):
    inv, token = brk.invite(brk.manager(), role="", max_uses=5)
    members, users = count(Member), count(User)
    data = join_data(brk.phone(), name=change.get("name", "Kept Name"), company=change.get("company", "Kept Co"))
    data.update({k: v for k, v in change.items() if v is not None})
    for k, v in change.items():
        if v is None:
            data.pop(k, None)
    r = client.post(f"/brokerage/join/{token}", data=data)
    html = html_of(r)
    assert r.status_code == 400 and problem in html
    assert count(Member) == members and count(User) == users
    db.session.refresh(inv)
    assert inv.uses == 0
    if "name" not in change:
        assert 'value="Kept Name"' in html
    if "company" not in change:
        assert 'value="Kept Co"' in html
    assert f'value="{data["pin"]}"' not in html and f'value="{data["confirm"]}"' not in html
    assert not signed_in(client)


def test_join_refuses_an_already_registered_phone(client, brk):
    existing = brk.member()
    inv, token = brk.invite(brk.manager(), role="buyer", max_uses=5)
    members = count(Member)
    r = client.post(f"/brokerage/join/{token}", data=join_data(access.format_phone(existing.phone_e164)))
    # test-change (cp4, D6): the join link can reach a stranger, so the answer no longer confirms
    # that the phone is a member; it is a generic refusal with the same 400 as other join errors
    html = html_of(r)
    assert r.status_code == 400 and auth_view.JOIN_REFUSED in html
    assert "already has an account" not in html
    assert count(Member) == members
    db.session.refresh(inv)
    assert inv.uses == 0


def test_join_with_a_member_phone_counts_toward_the_join_rate_limit(app, brk):
    existing = brk.member()
    _, token = brk.invite(brk.manager(), role="buyer", max_uses=50)
    client = app.test_client()
    ip = {"REMOTE_ADDR": fresh_ip()}
    data = join_data(access.format_phone(existing.phone_e164))
    for _ in range(rate_limit.FAIL_LIMIT):
        r = client.post(f"/brokerage/join/{token}", data=data, environ_base=ip)
        assert r.status_code == 400 and auth_view.JOIN_REFUSED in html_of(r)
    r = client.post(f"/brokerage/join/{token}", data=join_data(brk.phone()), environ_base=ip)
    assert r.status_code == 429 and "Too many tries" in html_of(r)
    assert count(Member) == 2


def test_join_counts_uses_until_max(app, brk):
    inv, token = brk.invite(brk.manager(), role="seller", max_uses=2)
    for _ in range(2):
        r = app.test_client().post(f"/brokerage/join/{token}", data=join_data(brk.phone()))
        assert r.status_code == 302
    db.session.refresh(inv)
    assert inv.uses == 2
    late = app.test_client()
    members = count(Member)
    assert late.get(f"/brokerage/join/{token}").status_code == 404
    r = late.post(f"/brokerage/join/{token}", data=join_data(brk.phone()))
    assert r.status_code == 404 and CLOSED in html_of(r) and count(Member) == members


def _expired(brk):
    inv, token = brk.invite(None, max_uses=5)
    inv.expires_at = utcnow() - dt.timedelta(seconds=1)
    db.session.commit()
    return token


def _revoked(brk):
    inv, token = brk.invite(None, max_uses=5)
    inv.revoked_at = utcnow()
    db.session.commit()
    return token


def _pin_reset_token(brk):
    return brk.invite(None, kind="pin_reset", member=brk.member())[1]


@pytest.mark.parametrize("make", [_expired, _revoked, _pin_reset_token, lambda brk: "no-such-token",
                                  lambda brk: "x" * 150])
def test_join_closed_tokens(client, brk, make):
    token = make(brk)
    members = count(Member)
    for r in (client.get(f"/brokerage/join/{token}"),
              client.post(f"/brokerage/join/{token}", data=join_data(brk.phone()))):
        html = html_of(r)
        assert r.status_code == 404 and CLOSED in html
        assert r.headers["Referrer-Policy"] == "no-referrer" and r.headers["Cache-Control"] == "no-store"
        assert 'name="pin"' not in html
    assert count(Member) == members


def test_join_lost_race_rolls_back(client, brk, monkeypatch):
    inv, token = brk.invite(brk.manager(), role="buyer", max_uses=1)
    members, users = count(Member), count(User)
    monkeypatch.setattr(services, "use_invite", lambda invite: False)
    phone = brk.phone()
    r = client.post(f"/brokerage/join/{token}", data=join_data(phone))
    assert r.status_code == 404 and CLOSED in html_of(r)
    assert count(Member) == members and count(User) == users and services.find_member_by_phone(phone) is None
    assert not signed_in(client)


def test_join_links_waiting_shares_and_lands_on_the_deal(client, brk):
    broker = brk.member("broker")
    seller = brk.member("seller")
    listing = brk.listing(seller)
    inv, token = brk.invite(broker, role="buyer", max_uses=1, listing=listing)
    other_inv, _ = brk.invite(broker, role="buyer", max_uses=1, listing=listing)
    someone = brk.member("buyer")
    waiting = Share(workspace_id=listing.workspace_id, listing_id=listing.id, from_id=broker.id, invite_id=inv.id)
    elsewhere = Share(workspace_id=listing.workspace_id, listing_id=listing.id, from_id=broker.id,
                      invite_id=other_inv.id)
    taken = Share(workspace_id=listing.workspace_id, listing_id=listing.id, from_id=broker.id, invite_id=inv.id,
                  to_member_id=someone.id)
    db.session.add_all([waiting, elsewhere, taken])
    db.session.commit()
    phone = brk.phone()
    r = client.post(f"/brokerage/join/{token}", data=join_data(phone))
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/brokerage/deals/{listing.ref}")
    new = services.find_member_by_phone(phone)
    for row in (waiting, elsewhere, taken):
        db.session.refresh(row)
    assert waiting.to_member_id == new.id
    assert elsewhere.to_member_id is None and taken.to_member_id == someone.id
    assert new.invited_by_id == broker.id


def test_join_when_already_a_member(client, brk):
    m = brk.member("seller")
    _, token = brk.invite(brk.manager(), role="buyer", max_uses=5)
    brk.login(client, m)
    r = client.get(f"/brokerage/join/{token}")
    html = html_of(r)
    assert r.status_code == 200 and "already a member" in html and f'href="{HOME}"' in html
    assert 'name="pin"' not in html
    members = count(Member)
    r = client.post(f"/brokerage/join/{token}", data=join_data(brk.phone()))
    assert r.status_code == 200 and "already a member" in html_of(r) and count(Member) == members


# --- PIN reset link --------------------------------------------------------------------------
def test_pin_reset_end_to_end(app, brk):
    m = brk.member("seller", name="Riley Private", company="Hidden Co")
    m.hard_locked, m.failed_pins = True, 10
    db.session.commit()
    old = app.test_client()
    brk.login(old, m)
    assert signed_in(old)
    inv, token = brk.invite(brk.manager(), kind="pin_reset", member=m)
    client = app.test_client()
    url = f"/brokerage/pin/{token}"
    r = client.get(url)
    html = html_of(r)
    assert r.status_code == 200 and f"ending in <strong>{m.phone_e164[-4:]}</strong>" in html
    assert r.headers["Referrer-Policy"] == "no-referrer" and r.headers["Cache-Control"] == "no-store"
    assert "Riley Private" not in html and "Hidden Co" not in html and m.phone_e164[2:] not in html
    assert_no_inline_script(html)

    for data, problem in (({"pin": "1234", "confirm": "1234"}, "too easy"),
                          ({"pin": NEW_PIN, "confirm": "1358"}, "do not match"),
                          ({"pin": "12", "confirm": "12"}, "4 to 6 digits")):
        r = client.post(url, data=data)
        assert r.status_code == 400 and problem in html_of(r)
        assert r.headers["Referrer-Policy"] == "no-referrer"
    db.session.refresh(inv)
    assert inv.uses == 0 and access.check_pin(m, brk.PIN)

    r = client.post(url, data={"pin": NEW_PIN, "confirm": NEW_PIN})
    assert r.status_code == 302 and r.headers["Location"].endswith(HOME)
    db.session.refresh(m)
    db.session.refresh(inv)
    assert access.check_pin(m, NEW_PIN) and not access.check_pin(m, brk.PIN)
    assert not m.hard_locked and m.failed_pins == 0 and inv.uses == 1
    assert "Your new PIN is set." in html_of(client.get(HOME))
    assert signed_in(client)
    assert not signed_in(old)  # every other session ended
    assert client.get(url).status_code == 404  # single use

    fresh = app.test_client()
    assert post_login(fresh, m.phone_e164, NEW_PIN).status_code == 302


def test_pin_reset_closed_cases(client, brk):
    disabled = brk.member(status="disabled")
    _, disabled_token = brk.invite(None, kind="pin_reset", member=disabled)
    _, join_token = brk.invite(None, max_uses=5)
    expired_inv, expired_token = brk.invite(None, kind="pin_reset", member=brk.member())
    expired_inv.expires_at = utcnow() - dt.timedelta(seconds=1)
    db.session.commit()
    for token in (disabled_token, join_token, expired_token, "nope"):
        for r in (client.get(f"/brokerage/pin/{token}"),
                  client.post(f"/brokerage/pin/{token}", data={"pin": NEW_PIN, "confirm": NEW_PIN})):
            assert r.status_code == 404 and "no longer works" in html_of(r)
            assert r.headers["Referrer-Policy"] == "no-referrer" and r.headers["Cache-Control"] == "no-store"
    db.session.refresh(disabled)
    assert access.check_pin(disabled, brk.PIN) and not signed_in(client)


def test_pin_reset_lost_race_changes_nothing(client, brk, monkeypatch):
    m = brk.member()
    _, token = brk.invite(None, kind="pin_reset", member=m)
    monkeypatch.setattr(services, "use_invite", lambda invite: False)
    r = client.post(f"/brokerage/pin/{token}", data={"pin": NEW_PIN, "confirm": NEW_PIN})
    assert r.status_code == 404
    db.session.refresh(m)
    assert access.check_pin(m, brk.PIN) and not signed_in(client)


# --- Me --------------------------------------------------------------------------------------
def test_me_needs_sign_in(client):
    r = client.get(ME)
    assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"]
    r = client.post(ME, data={"action": "profile", "name": "X"})
    assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"]


def test_me_for_a_signed_in_non_member_is_403(client, login, viewer):
    login(viewer)
    r = client.get(ME)
    assert r.status_code == 403 and "Members only" in html_of(r)


def test_me_shows_own_profile(client, brk):
    m = brk.member("seller", name="Sam Owner", company="Owner Energy")
    brk.login(client, m)
    r = client.get(ME)
    html = html_of(r)
    assert r.status_code == 200
    for text in (m.handle, f"Seller {m.handle}", "Sam Owner", access.format_phone(m.phone_e164), "Owner Energy"):
        assert text in html
    assert 'action="/brokerage/logout"' in html and "Sign out" in html
    assert 'href="/homebase"' not in html and ">Manager<" not in html
    assert_no_inline_script(html)


IDENTITY = ("The person who invited you, brokers who keep your number as a contact, members you text directly "
            "and desk managers can see who you are.")


@pytest.mark.parametrize("role, manager", [("buyer", False), ("broker", False), ("seller", True)])
def test_me_says_who_can_see_who_you_are(client, brk, role, manager):
    brk.login(client, brk.member(role, manager=manager))
    html = html_of(client.get(ME))
    assert "Market pages show you as" in html and "Everyone else sees you" not in html
    assert "Market pages show your market label, not your name." in html and IDENTITY in html
    assert "Only you and managers" not in html
    assert ("In a deal room, the buyer, the seller and the room's broker see each other's name, phone and company "
            "once the buyer and the seller both agree.") in html
    assert "Documents in a deal room are open to its buyer, seller and broker and to desk managers." in html
    assert ("As a broker, so can the people you invite or keep as contacts" in html) is (role == "broker")
    assert ("any member can find you by name in Messages" in html) is manager


def test_join_page_says_who_can_see_who_you_are(client, brk):
    _, token = brk.invite(brk.manager(), role="buyer")
    html = html_of(client.get(f"/brokerage/join/{token}"))
    assert "Market pages show your market label (your role and a short code), not your name." in html
    assert IDENTITY in html and "Others see only your role" not in html
    assert "the buyer, the seller and the room's broker see each other's name, phone and company" in html


def test_me_manager_sees_badge_and_homebase_link(client, brk):
    mgr = brk.manager()
    brk.login(client, mgr)
    html = html_of(client.get(ME))
    assert ">Manager<" in html and 'href="/homebase"' in html


def test_me_profile_edit(client, brk):
    m = brk.member("buyer", name="Old Name", company="Old Co")
    brk.login(client, m)
    r = client.post(ME, data={"action": "profile", "name": "  New Name ", "company": "  "})
    assert r.status_code == 302 and r.headers["Location"].endswith(ME)
    db.session.refresh(m)
    assert m.display_name == "New Name" and m.company is None and m.user.name == "New Name"
    assert "Saved." in html_of(client.get(ME))


@pytest.mark.parametrize("data, problem", [
    ({"name": ""}, "Enter your name"),
    ({"name": "n" * 121}, "Enter your name"),
    ({"name": "Fine", "company": "c" * 161}, "up to 160 characters"),
])
def test_me_profile_refusals(client, brk, data, problem):
    m = brk.member("buyer", name="Keep Me", company="Keep Co")
    brk.login(client, m)
    r = client.post(ME, data={"action": "profile", **data})
    assert r.status_code == 400 and problem in html_of(r)
    db.session.refresh(m)
    assert m.display_name == "Keep Me" and m.company == "Keep Co"


def test_me_pin_change_keeps_this_session_and_ends_others(app, brk):
    m = brk.member()
    this, other = app.test_client(), app.test_client()
    brk.login(this, m)
    brk.login(other, m)
    assert signed_in(this) and signed_in(other)
    r = this.post(ME, data={"action": "pin", "current": brk.PIN, "pin": NEW_PIN, "confirm": NEW_PIN})
    assert r.status_code == 302 and r.headers["Location"].endswith(ME)
    db.session.refresh(m)
    assert access.check_pin(m, NEW_PIN)
    assert signed_in(this)
    assert not signed_in(other)


def test_me_pin_change_keeps_a_remembered_session(app, brk):
    m = brk.member()
    this = app.test_client()
    post_login(this, m.phone_e164, brk.PIN, remember=True)
    r = this.post(ME, data={"action": "pin", "current": brk.PIN, "pin": NEW_PIN, "confirm": NEW_PIN})
    assert r.status_code == 302
    assert any(c.startswith("remember_token=") for c in r.headers.getlist("Set-Cookie"))
    assert signed_in(this)


@pytest.mark.parametrize("data, problem", [
    ({"current": "9999", "pin": NEW_PIN, "confirm": NEW_PIN}, "not your current PIN"),
    ({"current": "", "pin": NEW_PIN, "confirm": NEW_PIN}, "not your current PIN"),
    ({"current": "2468", "pin": "1234", "confirm": "1234"}, "too easy"),
    ({"current": "2468", "pin": NEW_PIN, "confirm": "7531"}, "do not match"),
])
def test_me_pin_change_refusals(client, brk, data, problem):
    m = brk.member()
    brk.login(client, m)
    r = client.post(ME, data={"action": "pin", **data})
    html = html_of(r)
    assert r.status_code == 400 and problem in html
    assert re.search(r"<details class=\"brk-filters\" open>\s*<summary>Change PIN", html)
    db.session.refresh(m)
    assert access.check_pin(m, brk.PIN) and signed_in(client)


def test_me_wrong_current_pin_counts_toward_lockout(client, brk):
    m = brk.member()
    brk.login(client, m)
    for n in range(5):
        r = client.post(ME, data={"action": "pin", "current": "9999", "pin": NEW_PIN, "confirm": NEW_PIN},
                        environ_base={"REMOTE_ADDR": fresh_ip()})
        assert r.status_code == 400
    db.session.refresh(m)
    assert m.failed_pins == 5 and services.lock_state(m) == "soft"
    r = client.post(ME, data={"action": "pin", "current": brk.PIN, "pin": NEW_PIN, "confirm": NEW_PIN})
    assert r.status_code == 429 and "Too many wrong PINs" in html_of(r)
    db.session.refresh(m)
    assert access.check_pin(m, brk.PIN) and not access.check_pin(m, NEW_PIN)


def test_me_unknown_action(client, brk):
    m = brk.member()
    brk.login(client, m)
    r = client.post(ME, data={"action": "delete-everything"})
    assert r.status_code == 400 and "Reload the page" in html_of(r)


def test_disabled_member_is_signed_out_of_me(client, brk):
    m = brk.member()
    post_login(client, m.phone_e164, brk.PIN)
    m.status = "disabled"
    db.session.commit()
    r = client.get(ME)
    assert r.status_code == 302 and r.headers["Location"].endswith(LOGIN)
    assert client.get(ME).status_code == 302
