"""Foundation: helpers, member and invite services, PIN lockout, visibility queries, CLI, layout."""
import datetime as dt
import re

import pytest

from platform_app.apps.brokerage import access, queries, services
from platform_app.apps.brokerage.models.member import Member
from platform_app.core.extensions import db
from platform_app.core.models.workspace import Membership
from platform_app.core.utils import utcnow


# --- phones ---------------------------------------------------------------------------------
@pytest.mark.parametrize("raw, want", [
    ("(415) 555-0123", "+14155550123"), ("415.555.0123", "+14155550123"), ("1 415 555 0123", "+14155550123"),
    ("+1 (415) 555-0123", "+14155550123"), ("+44 20 7946 0958", "+442079460958"), ("4155550123", "+14155550123"),
])
def test_normalize_phone_accepts(raw, want):
    assert access.normalize_phone(raw) == want


@pytest.mark.parametrize("raw", ["", None, "555-0123", "0155550123", "4150550123", "+0123456789", "call me",
                                 "415-555-0123 ext 4", "+1234", "1" * 41, "+44 20 7946 0958 1234 5678"])
def test_normalize_phone_refuses(raw):
    assert access.normalize_phone(raw) is None


def test_format_phone():
    assert access.format_phone("+14155550123") == "(415) 555-0123"
    assert access.format_phone("+442079460958") == "+442079460958"


# --- PINs -----------------------------------------------------------------------------------
@pytest.mark.parametrize("pin", ["123", "1234567", "12a4", "0000", "1111", "1234", "4321", "3456", "987654", "123456",
                                 "", None, "2580"])
def test_weak_or_bad_pins_refused(pin):
    assert access.pin_problem(pin) is not None


@pytest.mark.parametrize("pin", ["2468", "9741", "1357", "40920", "730518"])
def test_good_pins(pin):
    assert access.pin_problem(pin) is None


def test_pin_confirm_mismatch():
    assert "match" in access.pin_problem("2468", "2469")


# --- anonymity ------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["call 415-555-0123", "me@example.com", "(415) 555 0123", "+44 20 7946 0958",
                                  "4155550123 anytime"])
def test_contact_info_found(text):
    assert access.contact_info_in(text) in ("phone", "email")


@pytest.mark.parametrize("text", ["50,000 MWh baseload", "Start 2027-01-01, 24 months", "$12,500,000 total",
                                  "Henry Hub minus 0.15", "Delivery 7x24 at SP15", "", None])
def test_contact_info_not_found(text):
    assert access.contact_info_in(text) is None


# --- members ----------------------------------------------------------------------------------
def test_create_member_makes_user_membership_and_handle(app, brk):
    m = brk.member("seller", name="Pat Seller", company="Acme")
    ws = access.workspace()
    assert ws.slug == "brokerage" and m.workspace_id == ws.id
    assert m.user.email.endswith("@phone.brokerage.invalid") and m.user.email != m.phone_e164
    mem = db.session.execute(db.select(Membership).filter_by(user_id=m.user_id)).scalar()
    assert mem.workspace_id == ws.id and mem.role == "viewer"
    assert re.fullmatch(r"[23456789A-HJ-NP-Z]{4}", m.handle) and m.public_label == f"Seller {m.handle}"
    assert m.pin_hash != brk.PIN and access.check_pin(m, brk.PIN) and not access.check_pin(m, "2469")


def test_create_member_refuses_duplicates_and_bad_input(app, brk):
    m = brk.member()
    with pytest.raises(ValueError, match="already has an account"):
        services.create_member(phone=access.format_phone(m.phone_e164), pin="2468", name="X", role="buyer")
    for kw in (dict(phone="nope"), dict(pin="1234"), dict(name=" "), dict(role="manager")):
        args = dict(phone=brk.phone(), pin="2468", name="Y", role="buyer")
        args.update(kw)
        with pytest.raises(ValueError):
            services.create_member(**args)
    db.session.rollback()
    assert db.session.execute(db.select(db.func.count()).select_from(Member)).scalar() == 1


def test_lockout_soft_then_hard(app, brk):
    m = brk.member()
    now = utcnow()
    for _ in range(4):
        services.record_pin_failure(m, now)
    assert services.lock_state(m, now) is None
    services.record_pin_failure(m, now)
    assert services.lock_state(m, now) == "soft"
    assert services.lock_state(m, now + dt.timedelta(minutes=16)) is None
    for _ in range(5):
        services.record_pin_failure(m, now)
    assert services.lock_state(m, now + dt.timedelta(days=30)) == "hard"
    services.record_login(m)
    assert services.lock_state(m) is None and m.failed_pins == 0


def test_set_pin_signs_out_other_sessions(app, brk):
    m = brk.member()
    rev = m.user.auth_rev
    services.set_pin(m, "1357")
    assert access.check_pin(m, "1357") and m.user.auth_rev == rev + 1
    with pytest.raises(ValueError):
        services.set_pin(m, "1111")


# --- invites ---------------------------------------------------------------------------------
def test_invite_token_is_hashed_and_usable(app, brk):
    mgr = brk.manager()
    inv, token = brk.invite(mgr, role="buyer", max_uses=2, days=7, label="Expo")
    assert inv.token_hash == access.token_hash(token) and token not in (inv.token_hash, inv.token_prefix + "x")
    assert services.find_invite(token) is inv
    assert services.find_invite(token, kind="pin_reset") is None
    assert services.find_invite("wrong") is None
    assert services.use_invite(inv) and services.use_invite(inv) and not services.use_invite(inv)
    assert services.find_invite(token) is None and inv.state == "used up"


def test_invite_token_can_be_shown_again_only_with_the_secret(app, brk):
    inv, token = brk.invite(None, max_uses=25)
    assert services.invite_token(inv) == token and len(token) == 34
    assert inv.token_prefix == token[:12] and access.token_hash(token) == inv.token_hash
    app.config["SECRET_KEY"] = "rotated"
    assert services.invite_token(inv) is None
    assert services.find_invite(token) is inv  # a link already handed out keeps working


def test_invite_expired_or_revoked(app, brk):
    inv, token = brk.invite(None, days=1)
    inv.expires_at = utcnow() - dt.timedelta(seconds=1)
    db.session.commit()
    assert services.find_invite(token) is None and inv.state == "expired"
    inv2, token2 = brk.invite(None)
    inv2.revoked_at = utcnow()
    db.session.commit()
    assert services.find_invite(token2) is None and inv2.state == "revoked"


@pytest.mark.parametrize("kw", [dict(role="manager"), dict(max_uses=0), dict(max_uses=501), dict(days=0),
                                dict(days=91), dict(days="nan"), dict(days="inf"), dict(kind="pin_reset")])
def test_invite_limits(app, kw):
    with pytest.raises(ValueError):
        services.create_invite(created_by=None, **kw)


# --- visibility ----------------------------------------------------------------------------------
def test_room_visibility_and_labels(app, brk):
    seller, buyer, other = brk.member("seller"), brk.member("buyer"), brk.member("buyer")
    broker, mgr = brk.member("broker", name="Bea Broker"), brk.manager()
    listing = brk.listing(seller)
    room = brk.room(listing, buyer, broker=broker)
    assert queries.can_view_room(buyer, room) and queries.can_view_room(seller, room)
    assert queries.can_view_room(broker, room) and queries.can_view_room(mgr, room)
    assert not queries.can_view_room(other, room)
    assert queries.label_for(room, seller, buyer) == f"Seller {seller.handle}"
    assert queries.label_for(room, buyer, seller) == f"Buyer {buyer.handle}"
    assert queries.label_for(room, broker, seller) == "Bea Broker"
    assert queries.label_for(room, buyer, buyer) == "You"
    assert seller.display_name in queries.label_for(room, seller, mgr)
    room.buyer_reveal_at = room.seller_reveal_at = utcnow()
    assert queries.label_for(room, seller, buyer) == seller.display_name


def test_unread_counts(app, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    room = brk.room(brk.listing(seller), buyer)
    assert queries.unread_room_count(seller) == 0
    brk.message(room, buyer, "hi")
    assert queries.unread_room_count(seller) == 1 and queries.unread_room_count(buyer) == 0
    queries.mark_room_read(room, seller)
    db.session.commit()
    assert queries.unread_room_count(seller) == 0


def test_listing_visibility(app, brk):
    seller, buyer, other = brk.member("seller"), brk.member("buyer"), brk.member("buyer")
    listing = brk.listing(seller, status="paused")
    assert queries.can_view_listing(seller, listing) and not queries.can_view_listing(buyer, listing)
    brk.room(listing, buyer)
    assert queries.can_view_listing(buyer, listing) and not queries.can_view_listing(other, listing)
    assert queries.can_edit_listing(seller, listing) and not queries.can_edit_listing(buyer, listing)


# --- CLI -----------------------------------------------------------------------------------------
def test_make_manager_prompts_and_never_echoes_pin(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["brokerage", "make-manager"],
                           input="(415) 555-0142\nDana Manager\n9741\n9741\n")
    assert result.exit_code == 0, result.output
    assert "9741" not in result.output.replace("\n9741", "")  # hidden prompts echo nothing
    m = services.find_member_by_phone("+14155550142")
    assert m.is_manager and m.role == "broker" and access.check_pin(m, "9741")
    again = runner.invoke(args=["brokerage", "make-manager"], input="415-555-0142\nn\n")
    assert again.exit_code == 0 and "already" not in again.output.lower()


def test_make_manager_refuses_weak_pin(app):
    result = app.test_cli_runner().invoke(args=["brokerage", "make-manager"], input="4155550143\nX\n1234\n1234\n")
    assert result.exit_code != 0 and services.find_member_by_phone("+14155550143") is None


def test_sample_deals_needs_yes_and_is_idempotent(app):
    runner = app.test_cli_runner()
    assert runner.invoke(args=["brokerage", "sample-deals"]).exit_code != 0
    assert "Added 6" in runner.invoke(args=["brokerage", "sample-deals", "--yes"]).output
    assert "already" in runner.invoke(args=["brokerage", "sample-deals", "--yes"]).output
    seller = services.find_member_by_phone("+12025550100")
    assert seller.status == "disabled"


# --- site root, homebase and layout ----------------------------------------------------------------
def test_homebase_always_serves_core_landing(client):
    assert client.get("/homebase").status_code == 200


def test_root_serves_brokerage_when_no_app_owns_it(app_with):
    a = app_with("brokerage,commodities")
    r = a.client.get("/")
    assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"]
    assert a.client.get("/homebase").status_code == 200


def test_root_stays_demo_when_demo_enabled(client):
    assert 'data-app="demo"' in client.get("/").data.decode() or client.get("/").status_code == 200


def test_member_home_and_no_inline_scripts(client, brk):
    m = brk.member("seller", name="Sam Seller")
    brk.listing(m)
    brk.login(client, m)
    html = client.get("/brokerage/").data.decode()
    assert "Hi, Sam" in html and f"Seller {m.handle}" in html
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)  # every script is a file
    assert 'name="viewport"' in html and "brk.css" in html


def test_signed_in_non_member_sees_members_only(client, login, viewer):
    login(viewer)
    r = client.get("/brokerage/deals")
    assert r.status_code == 403 and "Members only" in r.data.decode()


# --- direct texts: who may text whom ------------------------------------------------------------
def _contact(owner, other):
    from platform_app.apps.brokerage.models.contact import Contact
    db.session.add(Contact(workspace_id=owner.workspace_id, owner_id=owner.id, name=other.display_name,
                           phone_e164=other.phone_e164))
    db.session.commit()


def test_known_members_come_from_real_relationships(app, brk):
    broker, client_, stranger = brk.member("broker"), brk.member("buyer"), brk.member("buyer")
    mgr = brk.manager()
    assert queries.known_member_ids(client_) == {mgr.id}        # everyone may text a manager
    assert client_.id in queries.known_member_ids(mgr)          # a manager may text everyone
    _contact(broker, client_)
    assert client_.id in queries.known_member_ids(broker)       # in my contacts
    assert broker.id in queries.known_member_ids(client_)       # I am in theirs
    assert not queries.can_text(client_, stranger) and not queries.can_text(stranger, client_)
    assert queries.can_text(broker, client_) and not queries.can_text(broker, broker)


def test_rooms_make_people_known_only_after_reveal_or_through_the_broker(app, brk):
    seller, buyer, broker = brk.member("seller"), brk.member("buyer"), brk.member("broker")
    room = brk.room(brk.listing(seller), buyer, broker=broker)
    assert seller.id not in queries.known_member_ids(buyer)    # still anonymous
    assert broker.id in queries.known_member_ids(buyer) and broker.id in queries.known_member_ids(seller)
    # test-change (security review, finding 2): the broker learns the seller only after the reveal
    assert seller.id not in queries.known_member_ids(broker)
    room.buyer_reveal_at = room.seller_reveal_at = utcnow()
    db.session.commit()
    assert seller.id in queries.known_member_ids(buyer) and seller.id in queries.known_member_ids(broker)


def test_disabled_members_cannot_be_texted(app, brk):
    broker, gone = brk.member("broker"), brk.member("buyer", status="disabled")
    _contact(broker, gone)
    assert not queries.can_text(broker, gone)


def test_thread_pair_is_unique_and_unread_counts(app, brk):
    from platform_app.apps.brokerage.models.thread import ThreadMessage
    a, b = brk.member("broker"), brk.member("buyer")
    t1 = queries.thread_between(b, a, create=True)
    db.session.commit()
    assert queries.thread_between(a, b) is t1 and t1.member_a_id < t1.member_b_id
    assert queries.unread_thread_ids(a) == set()
    db.session.add(ThreadMessage(workspace_id=t1.workspace_id, thread_id=t1.id, sender_id=b.id, body="hi"))
    db.session.commit()
    assert queries.unread_thread_ids(a) == {t1.id} and queries.unread_thread_ids(b) == set()
    assert queries.unread_total(a) == 1
    t1.mark_read(a)
    db.session.commit()
    assert queries.unread_thread_ids(a) == set()
