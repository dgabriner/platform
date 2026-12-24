"""Deal rooms: "I'm interested", the inbox, messages, the mutual reveal and stage moves
(spec ab1-brokerage-prototype, acceptance criteria 6 and 7)."""
import datetime as dt
import re

import pytest

from platform_app.apps.brokerage import access, constants, queries
from platform_app.apps.brokerage.models.listing import Share
from platform_app.apps.brokerage.models.room import Message, Room, RoomRead
from platform_app.apps.brokerage.views import rooms as rooms_view
from platform_app.core.extensions import db
from platform_app.core.models.alert import Notification
from platform_app.core.utils import utcnow

HX = {"HX-Request": "true"}
INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>")


# --- helpers ----------------------------------------------------------------------------------
def _html(r):
    return r.get_data(as_text=True)


def _people(brk):
    seller = brk.member("seller", name="Sally Quietseller", company="Hushwater Energy LLC")
    buyer = brk.member("buyer", name="Bruno Hiddenbuyer", company="Shadowgrid Partners")
    return seller, buyer


def _identity(m):
    bits = [m.display_name, m.phone_e164, m.phone_e164[2:], access.format_phone(m.phone_e164)]
    return bits + ([m.company] if m.company else [])


def assert_hidden(html, *members):
    for m in members:
        for bit in _identity(m):
            assert bit not in html, f"{bit!r} must not be on this page"


def assert_shown(html, m):
    assert m.display_name in html
    assert access.format_phone(m.phone_e164) in html and f'href="tel:{m.phone_e164}"' in html
    if m.company:
        assert m.company in html


def _notes(member):
    return db.session.execute(
        db.select(Notification).filter_by(user_id=member.user_id, kind="brokerage").order_by(Notification.id)
    ).scalars().all()


def _msgs(room):
    return db.session.execute(db.select(Message).filter_by(room_id=room.id).order_by(Message.id)).scalars().all()


def _rooms():
    return db.session.execute(db.select(Room).order_by(Room.id)).scalars().all()


def _share(listing, sender, to, when=None):
    row = Share(workspace_id=listing.workspace_id, listing_id=listing.id, from_id=sender.id, to_member_id=to.id,
                created_at=when or utcnow())
    db.session.add(row)
    db.session.commit()
    return row


def _url(room, tail=""):
    return f"/brokerage/rooms/{room.id}{tail}"


def _interest(client, listing):
    return client.post(f"/brokerage/deals/{listing.ref}/interest")


# --- "I'm interested" -----------------------------------------------------------------------
def test_buyer_opens_room_and_seller_is_told(client, brk):
    seller, buyer = _people(brk)
    listing = brk.listing(seller)
    brk.login(client, buyer)
    r = _interest(client, listing)
    [room] = _rooms()
    assert r.status_code == 302 and r.headers["Location"].endswith(_url(room))
    assert (room.buyer_id, room.seller_id, room.broker_id) == (buyer.id, seller.id, None)
    assert room.stage == "inquiry" and room.workspace_id == access.workspace_id() and room.last_message_at
    [msg] = _msgs(room)
    assert msg.kind == "system" and msg.sender_id is None
    assert msg.body == f"Buyer {buyer.handle} is interested in {listing.ref}."
    [note] = _notes(seller)
    assert note.url == _url(room) and listing.ref in note.title
    assert_hidden(note.title + note.body, buyer)
    assert _notes(buyer) == []
    assert queries.unread_room_ids(seller) == {room.id} and queries.unread_room_ids(buyer) == set()


def test_interest_ref_is_case_insensitive(client, brk):
    seller, buyer = _people(brk)
    listing = brk.listing(seller)
    brk.login(client, buyer)
    assert client.post(f"/brokerage/deals/{listing.ref.lower()}/interest").status_code == 302
    assert len(_rooms()) == 1


def test_second_tap_reuses_the_room(client, brk):
    seller, buyer = _people(brk)
    listing = brk.listing(seller)
    brk.login(client, buyer)
    first = _interest(client, listing)
    second = _interest(client, listing)
    assert first.headers["Location"] == second.headers["Location"]
    [room] = _rooms()
    assert len(_msgs(room)) == 1 and len(_notes(seller)) == 1


@pytest.mark.parametrize("owner_role", ["seller", "broker"])
def test_owner_cannot_open_room_on_own_listing(client, brk, owner_role):
    owner = brk.member(owner_role)
    listing = brk.listing(owner)
    brk.login(client, owner)
    assert _interest(client, listing).status_code == 403
    assert _rooms() == []


def test_manager_owner_cannot_open_room_on_own_listing(client, brk):
    mgr = brk.manager()
    listing = brk.listing(mgr)
    brk.login(client, mgr)
    assert _interest(client, listing).status_code == 403


def test_seller_role_cannot_open_rooms(client, brk):
    seller, _ = _people(brk)
    other_seller = brk.member("seller")
    listing = brk.listing(seller)
    brk.login(client, other_seller)
    assert _interest(client, listing).status_code == 403
    assert _rooms() == []


@pytest.mark.parametrize("status", ["paused", "under_contract", "closed", "withdrawn"])
def test_listing_that_is_not_active_is_404(client, brk, status):
    seller, buyer = _people(brk)
    listing = brk.listing(seller, status=status)
    brk.login(client, buyer)
    assert _interest(client, listing).status_code == 404
    assert _rooms() == []


def test_not_active_is_404_even_for_a_party(client, brk):
    seller, buyer = _people(brk)
    listing = brk.listing(seller)
    brk.room(listing, buyer)
    listing.status = "paused"
    db.session.commit()
    brk.login(client, buyer)
    assert _interest(client, listing).status_code == 404


def test_unknown_ref_is_404(client, brk):
    buyer = brk.member("buyer")
    brk.login(client, buyer)
    assert client.post("/brokerage/deals/D-NOPE9/interest").status_code == 404


def test_interest_needs_sign_in_and_post(client, brk):
    seller, _ = _people(brk)
    listing = brk.listing(seller)
    r = _interest(client, listing)
    assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"]
    brk.login(client, brk.member("buyer"))
    assert client.get(f"/brokerage/deals/{listing.ref}/interest").status_code == 405


def test_manager_can_open_a_room(client, brk):
    seller, _ = _people(brk)
    listing = brk.listing(seller)
    mgr = brk.manager(role="seller")
    brk.login(client, mgr)
    assert _interest(client, listing).status_code == 302
    [room] = _rooms()
    assert room.buyer_id == mgr.id


def test_broker_comes_from_the_inviting_brokers_share(client, brk):
    # test-change (security review, finding 3): a share attaches a broker only when that broker
    # invited the buyer; any other broker's share (even a newer one) attaches nobody.
    seller, buyer = _people(brk)
    old_broker = brk.member("broker", name="Olive Oldbroker")
    new_broker = brk.member("broker", name="Nina Newbroker")
    buyer.invited_by_id = new_broker.id
    db.session.commit()
    listing, other_listing = brk.listing(seller), brk.listing(seller)
    now = utcnow()
    _share(listing, new_broker, buyer, now - dt.timedelta(days=3))
    _share(listing, old_broker, buyer, now - dt.timedelta(days=2))  # newer, but not the inviter
    _share(other_listing, old_broker, buyer, now)            # another deal
    _share(listing, old_broker, brk.member("buyer"), now)    # someone else
    brk.login(client, buyer)
    _interest(client, listing)
    [room] = _rooms()
    assert room.broker_id == new_broker.id
    assert len(_notes(new_broker)) == 1 and _notes(old_broker) == [] and len(_notes(seller)) == 1
    assert _notes(new_broker)[0].url == _url(room)


def test_a_share_from_a_broker_who_did_not_invite_the_buyer_attaches_nobody(client, brk):
    seller, buyer = _people(brk)
    stranger = brk.member("broker", name="Pushy Prebroker")
    listing = brk.listing(seller)
    _share(listing, stranger, buyer)
    brk.login(client, buyer)
    _interest(client, listing)
    [room] = _rooms()
    assert room.broker_id is None and _notes(stranger) == []


def test_broker_who_opens_is_the_buyer_side(client, brk):
    seller, _ = _people(brk)
    broker, other_broker = brk.member("broker"), brk.member("broker")
    listing = brk.listing(seller)
    _share(listing, other_broker, broker)
    brk.login(client, broker)
    _interest(client, listing)
    [room] = _rooms()
    assert room.buyer_id == broker.id and room.broker_id is None
    assert _msgs(room)[0].body == f"Buyer {broker.handle} is interested in {listing.ref}."
    assert _notes(other_broker) == []


def test_share_from_the_listing_owner_is_not_a_broker(client, brk):
    owner = brk.member("broker")
    buyer = brk.member("buyer")
    listing = brk.listing(owner)
    _share(listing, owner, buyer)
    brk.login(client, buyer)
    _interest(client, listing)
    [room] = _rooms()
    assert room.seller_id == owner.id and room.broker_id is None


def test_double_tap_race_lands_in_the_existing_room(client, brk, monkeypatch):
    seller, buyer = _people(brk)
    listing = brk.listing(seller)
    existing = brk.room(listing, buyer)
    real, calls = rooms_view._find_room, []

    def first_miss(listing_id, buyer_id):
        calls.append(listing_id)
        return None if len(calls) == 1 else real(listing_id, buyer_id)

    monkeypatch.setattr(rooms_view, "_find_room", first_miss)
    brk.login(client, buyer)
    r = _interest(client, listing)
    assert r.status_code == 302 and r.headers["Location"].endswith(_url(existing))
    assert len(calls) == 2 and len(_rooms()) == 1 and _notes(seller) == []


# --- inbox -------------------------------------------------------------------------------------
def _row(html, room):
    m = re.search(r'<li><a href="[^"]*" data-room="%d">(.*?)</a></li>' % room.id, html, re.S)
    assert m, f"room {room.id} is not in the inbox"
    return m.group(1)


def test_seller_inbox_rows(client, brk):
    seller, buyer = _people(brk)
    buyer2 = brk.member("buyer", name="Second Buyerperson", company="Other Gas Co")
    listing = brk.listing(seller, energy_type="natural_gas", quantity=2500.0, quantity_unit="MMBtu")
    r1, r2 = brk.room(listing, buyer), brk.room(listing, buyer2)
    brk.message(r1, buyer, "Is the start date firm?")
    brk.message(r2, None, "A system line")
    queries.mark_room_read(r2, seller)
    db.session.commit()
    brk.login(client, seller)
    html = _html(client.get("/brokerage/inbox"))
    row1, row2 = _row(html, r1), _row(html, r2)
    assert listing.ref in row1 and "Natural gas" in row1 and "2,500 MMBtu" in row1
    assert f"Buyer {buyer.handle}" in row1 and f"Buyer {buyer2.handle}" in row2
    assert "Is the start date firm?" in row1 and "<em>A system line</em>" in row2
    assert "data-unread" in row1 and "data-unread" not in row2
    assert "Inquiry" in row1
    assert_hidden(html, buyer, buyer2)
    assert "All rooms" not in html


def test_buyer_inbox_shows_the_seller_label(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    brk.message(room, seller, "Thanks for your interest")
    brk.login(client, buyer)
    row = _row(_html(client.get("/brokerage/inbox")), room)
    assert f"Seller {seller.handle}" in row and "data-unread" in row
    assert_hidden(row, seller)


def test_inbox_newest_activity_first(client, brk):
    seller, buyer = _people(brk)
    older, newer = brk.room(brk.listing(seller), buyer), brk.room(brk.listing(seller), buyer)
    brk.message(newer, seller, "later")
    older.last_message_at = utcnow() - dt.timedelta(days=1)
    db.session.commit()
    brk.login(client, buyer)
    html = _html(client.get("/brokerage/inbox"))
    assert html.index(f'data-room="{newer.id}"') < html.index(f'data-room="{older.id}"')


def test_inbox_snippet_is_cut_to_60_characters(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    text = "abcdefghij" * 10
    brk.message(room, buyer, text)
    brk.login(client, seller)
    row = _row(_html(client.get("/brokerage/inbox")), room)
    assert text[:59] + "\u2026" in row and text[:60] not in row


def test_broker_inbox_shows_both_sides(client, brk):
    seller, buyer = _people(brk)
    broker = brk.member("broker", name="Bea Broker")
    room = brk.room(brk.listing(seller), buyer, broker=broker)
    brk.login(client, broker)
    row = _row(_html(client.get("/brokerage/inbox")), room)
    assert f"Seller {seller.handle} \u00b7 Buyer {buyer.handle}" in row
    assert_hidden(row, seller, buyer)


def test_inbox_after_reveal_shows_names_to_parties(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer, revealed=True)
    brk.login(client, buyer)
    row = _row(_html(client.get("/brokerage/inbox")), room)
    assert seller.display_name in row and "Identities shared" in row


def test_inbox_empty_state(client, brk):
    brk.login(client, brk.member("buyer"))
    html = _html(client.get("/brokerage/inbox"))
    assert "No deal rooms yet" in html and 'href="/brokerage/deals"' in html


def test_manager_all_rooms_toggle(client, brk):
    seller, buyer = _people(brk)
    listing = brk.listing(seller)
    room = brk.room(listing, buyer)
    mgr = brk.manager()
    brk.login(client, mgr)
    mine = _html(client.get("/brokerage/inbox"))
    assert "All rooms" in mine and listing.ref not in mine
    every = _html(client.get("/brokerage/inbox?all=1"))
    row = _row(every, room)
    assert listing.ref in row and seller.display_name in row and buyer.display_name in row


def test_all_rooms_is_ignored_for_non_managers(client, brk):
    seller, buyer = _people(brk)
    listing = brk.listing(seller)
    brk.room(listing, buyer)
    brk.login(client, brk.member("buyer"))
    html = _html(client.get("/brokerage/inbox?all=1"))
    assert listing.ref not in html and "All rooms" not in html and "No deal rooms yet" in html


# --- the room page -----------------------------------------------------------------------------
def test_room_before_reveal_is_anonymous_both_ways(client, brk):
    seller, buyer = _people(brk)
    listing = brk.listing(seller)
    room = brk.room(listing, buyer)
    brk.message(room, buyer, "Hello there")
    for viewer, other, label in ((buyer, seller, "Seller"), (seller, buyer, "Buyer")):
        brk.login(client, viewer)
        r = client.get(_url(room))
        html = _html(r)
        assert r.status_code == 200
        assert_hidden(html, other)
        assert f"{label} {other.handle}" in html and "Hello there" in html
        assert "Agree to share who I am" in html and 'name="body"' in html
        assert f'hx-get="{_url(room, "/messages")}"' in html and 'hx-trigger="every 10s"' in html
        assert 'hx-swap="innerHTML"' in html and "data-scroll-bottom" in html
        assert f'href="/brokerage/deals/{listing.ref}"' in html
        assert 'class="on" aria-current="step">Inquiry<' in html and ">Declined<" not in html
        assert 'id="docs"' not in html and 'type="file"' not in html
        assert not INLINE_SCRIPT.search(html) and " onclick=" not in html and " onsubmit=" not in html
        brk.logout(client)


def test_room_page_marks_read_for_parties(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    brk.message(room, buyer, "hi")
    assert queries.unread_room_ids(seller) == {room.id}
    brk.login(client, seller)
    client.get(_url(room))
    assert queries.unread_room_ids(seller) == set()


@pytest.mark.parametrize("role", ["buyer", "seller", "broker"])
def test_stranger_gets_404_on_every_room_route(client, brk, role):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer, revealed=True)
    brk.login(client, brk.member(role))
    calls = [("get", ""), ("get", "/messages"), ("post", "/messages"), ("post", "/reveal"), ("post", "/stage"),
             ("post", "/documents")]
    for method, tail in calls:
        r = getattr(client, method)(_url(room, tail), data={"body": "hi", "stage": "contract"})
        assert r.status_code == 404, (method, tail)
    assert client.get("/brokerage/rooms/999999").status_code == 404
    assert len(_msgs(room)) == 0 and room.stage == "revealed"


def test_signed_out_goes_to_brokerage_login(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    for method, tail in [("get", ""), ("get", "/messages"), ("post", "/messages"), ("post", "/reveal"),
                         ("post", "/stage"), ("post", "/documents")]:
        r = getattr(client, method)(_url(room, tail))
        assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"], (method, tail)
    r = client.get("/brokerage/inbox")
    assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"]


def test_manager_view_shows_identities_and_is_read_only(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    mgr = brk.manager()
    brk.login(client, mgr)
    html = _html(client.get(_url(room)))
    assert "Manager view" in html and "Manager view is read only." in html
    assert_shown(html, seller)
    assert_shown(html, buyer)
    assert 'name="body"' not in html and "Agree to share who I am" not in html
    assert "Decline this inquiry" in html
    assert client.post(_url(room, "/messages"), data={"body": "hello"}).status_code == 403
    assert client.post(_url(room, "/reveal")).status_code == 403
    assert _msgs(room) == [] and room.buyer_reveal_at is None
    assert db.session.execute(db.select(RoomRead).filter_by(member_id=mgr.id)).first() is None


def test_broker_is_named_from_the_start_but_nothing_more(client, brk):
    seller, buyer = _people(brk)
    broker = brk.member("broker", name="Bea Namedbroker", company="Bea Brokerage Inc")
    room = brk.room(brk.listing(seller), buyer, broker=broker)
    brk.login(client, seller)
    html = _html(client.get(_url(room)))
    assert "Bea Namedbroker" in html and broker.company not in html
    assert access.format_phone(broker.phone_e164) not in html
    assert_hidden(html, buyer)
    brk.logout(client)
    brk.login(client, broker)
    html = _html(client.get(_url(room)))
    assert "Agree to share who I am" not in html and "Names show here once the buyer and the seller both agree" in html
    assert 'name="body"' in html
    assert_hidden(html, seller, buyer)


def test_room_with_declined_stage_shows_it(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer, stage="declined")
    brk.login(client, buyer)
    html = _html(client.get(_url(room)))
    assert 'class="on" aria-current="step">Declined<' in html
    assert "This room is closed for new messages." in html and 'name="body"' not in html
    assert "Agree to share who I am" not in html


# --- messages ------------------------------------------------------------------------------------
def test_post_message_saves_and_redirects(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    brk.login(client, buyer)
    r = client.post(_url(room, "/messages"), data={"body": "  Can you do 24 months?  "})
    assert r.status_code == 302 and r.headers["Location"].endswith(_url(room, "#compose"))
    [msg] = _msgs(room)
    assert (msg.body, msg.kind, msg.sender_id) == ("Can you do 24 months?", "text", buyer.id)
    assert room.last_message_at == msg.created_at and room.stage == "inquiry"
    html = _html(client.get(_url(room)))
    assert '<div class="brk-msg mine" data-msg="%d"><span class="who">You</span>Can you do 24 months?' % msg.id in html
    part = client.get(_url(room, "/messages"))
    body = _html(part)
    assert part.status_code == 200 and "Can you do 24 months?" in body
    assert "<html" not in body.lower() and "brk-tabs" not in body and 'id="brk-after"' in body
    brk.logout(client)
    brk.login(client, seller)
    body = _html(client.get(_url(room, "/messages")))
    assert f'<span class="who">Buyer {buyer.handle}</span>' in body and "brk-msg mine" not in body


def test_htmx_send_returns_the_partial_and_clears_the_box(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    brk.login(client, buyer)
    r = client.post(_url(room, "/messages"), data={"body": "Sent with htmx"}, headers=HX)
    html = _html(r)
    assert r.status_code == 200 and "Sent with htmx" in html and "<html" not in html.lower()
    assert re.search(r'<textarea id="brk-body"[^>]*hx-swap-oob="true"', html)
    assert '<div id="brk-compose-error" hx-swap-oob="true"></div>' in html
    assert len(_msgs(room)) == 1


def test_poll_answers_204_when_nothing_is_new(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    first = brk.message(room, buyer, "one")
    brk.login(client, seller)
    r = client.get(_url(room, f"/messages?after={first.id}"))
    assert r.status_code == 204 and r.data == b""
    assert client.get(_url(room, "/messages?after=junk")).status_code == 200
    second = brk.message(room, buyer, "two")
    html = _html(client.get(_url(room, f"/messages?after={first.id}")))
    assert "two" in html and "one" in html and 'id="brk-room-notice"' not in html
    assert f'value="{second.id}"' in html
    assert queries.unread_room_ids(seller) == set()
    brk.message(room, None, "Buyer agreed to share who they are.")
    html = _html(client.get(_url(room, f"/messages?after={second.id}")))
    assert '<div id="brk-room-notice" hx-swap-oob="true">' in html


def test_long_threads_show_the_newest_messages(client, brk, monkeypatch):
    monkeypatch.setattr(rooms_view, "MESSAGES_SHOWN", 3)
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    for n in range(1, 4):
        brk.message(room, buyer, f"note-{n}")
    brk.login(client, seller)
    html = _html(client.get(_url(room, "/messages")))
    assert "note-1" in html and "Older messages are not shown." not in html
    brk.message(room, buyer, "note-4")
    html = _html(client.get(_url(room, "/messages")))
    assert "note-1" not in html and "note-2" in html and "note-4" in html
    assert "Older messages are not shown." in html
    assert html.index("note-2") < html.index("note-4")


@pytest.mark.parametrize("body, error", [("", "Write a message first."), ("   ", "Write a message first."),
                                         ("x" * (constants.MESSAGE_MAX + 1), "Keep messages under")])
def test_empty_or_too_long_message_refused(client, brk, body, error):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    brk.login(client, buyer)
    r = client.post(_url(room, "/messages"), data={"body": body}, follow_redirects=True)
    assert error in _html(r) and _msgs(room) == []


def test_longest_message_is_accepted(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    brk.login(client, buyer)
    client.post(_url(room, "/messages"), data={"body": "y" * constants.MESSAGE_MAX})
    assert len(_msgs(room)[0].body) == constants.MESSAGE_MAX


@pytest.mark.parametrize("body", ["Call me at 415-555-0199", "write to pat@example.com", "cell (212) 555 0123 ok"])
def test_contact_info_refused_before_the_reveal(client, brk, body):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    brk.login(client, buyer)
    r = client.post(_url(room, "/messages"), data={"body": body}, follow_redirects=True)
    assert access.CONTACT_INFO_ERROR in _html(r) and _msgs(room) == []
    r = client.post(_url(room, "/messages"), data={"body": body}, headers=HX)
    html = _html(r)
    assert r.status_code == 200 and access.CONTACT_INFO_ERROR in html
    assert '<div id="brk-compose-error" hx-swap-oob="true"><div class="flash error"' in html
    assert 'id="brk-body"' not in html  # the draft stays in the box
    assert _msgs(room) == []


def test_contact_info_allowed_after_the_reveal(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer, revealed=True)
    brk.login(client, buyer)
    client.post(_url(room, "/messages"), data={"body": "Call me at 415-555-0199"})
    assert [m.body for m in _msgs(room)] == ["Call me at 415-555-0199"]


def test_links_in_room_messages_stay_plain_text_until_the_reveal(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    brk.message(room, buyer, "Our deck: https://buyer.example/deck?x=1&y=2 <b>hi</b>")
    shown = "https://buyer.example/deck?x=1&amp;y=2"
    anchor = f'<a href="{shown}" rel="noopener noreferrer" target="_blank">{shown}</a>'

    def check(who, linked):
        brk.login(client, who)
        for html in (_html(client.get(_url(room))), _html(client.get(_url(room, "/messages")))):
            assert shown in html and "&lt;b&gt;hi&lt;/b&gt;" in html and "<b>hi" not in html
            assert (anchor in html) is linked
            assert ('<a href="https://buyer.example' in html) is linked
        brk.logout(client)

    for who in (seller, buyer, brk.manager()):
        check(who, False)
    room.seller_reveal_at = utcnow()               # one side agreeing is not enough
    db.session.commit()
    check(seller, False)
    room.buyer_reveal_at = utcnow()
    room.stage = "revealed"
    db.session.commit()
    check(seller, True)
    check(buyer, True)


@pytest.mark.parametrize("stage", ["declined", "closed"])
def test_closed_rooms_refuse_messages(client, brk, stage):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer, stage=stage, revealed=stage == "closed")
    for who in (buyer, seller):
        brk.login(client, who)
        r = client.post(_url(room, "/messages"), data={"body": "anyone there?"}, follow_redirects=True)
        assert "This room is closed" in _html(r)
        brk.logout(client)
    assert _msgs(room) == []


def test_broker_party_can_post(client, brk):
    seller, buyer = _people(brk)
    broker = brk.member("broker")
    room = brk.room(brk.listing(seller), buyer, broker=broker)
    brk.login(client, broker)
    assert client.post(_url(room, "/messages"), data={"body": "Introducing you two"}).status_code == 302
    assert _msgs(room)[0].sender_id == broker.id and room.stage == "inquiry"


def test_seller_first_message_moves_to_negotiating(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    brk.login(client, buyer)
    client.post(_url(room, "/messages"), data={"body": "Hi"})
    assert room.stage == "inquiry"
    brk.logout(client)
    brk.login(client, seller)
    client.post(_url(room, "/messages"), data={"body": "Hello back"})
    assert room.stage == "negotiating"
    client.post(_url(room, "/messages"), data={"body": "More"})
    assert room.stage == "negotiating"


def test_seller_message_after_reveal_keeps_the_stage(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer, revealed=True)
    brk.login(client, seller)
    client.post(_url(room, "/messages"), data={"body": "Docs coming"})
    assert room.stage == "revealed"


def test_message_notifications_once_per_unread_burst(client, brk):
    seller, buyer = _people(brk)
    broker = brk.member("broker")
    room = brk.room(brk.listing(seller), buyer, broker=broker)
    brk.login(client, buyer)
    client.post(_url(room, "/messages"), data={"body": "first"})
    assert len(_notes(seller)) == 1 and len(_notes(broker)) == 1
    assert _notes(seller)[0].url == _url(room)
    assert_hidden(_notes(seller)[0].title + _notes(seller)[0].body, buyer)
    client.post(_url(room, "/messages"), data={"body": "second"})
    assert len(_notes(seller)) == 1 and len(_notes(broker)) == 1  # they had not read "first" yet
    queries.mark_room_read(room, seller)
    db.session.commit()
    client.post(_url(room, "/messages"), data={"body": "third"})
    assert len(_notes(seller)) == 2 and len(_notes(broker)) == 1
    assert _notes(buyer) == []


# --- reveal ------------------------------------------------------------------------------------------
def test_reveal_one_side_then_both(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    brk.login(client, buyer)
    r = client.post(_url(room, "/reveal"))
    assert r.status_code == 302 and r.headers["Location"].endswith(_url(room))
    first_at = room.buyer_reveal_at
    assert first_at is not None and room.seller_reveal_at is None and room.stage == "inquiry"
    assert _msgs(room)[-1].body == f"Buyer {buyer.handle} agreed to share who they are."
    assert len(_notes(seller)) == 1 and _notes(seller)[0].url == _url(room)
    html = _html(client.get(_url(room)))
    assert "You agreed." in html and "The seller has not agreed yet" in html
    assert "Agree to share who I am" not in html
    assert_hidden(html, seller)
    client.post(_url(room, "/reveal"))                      # a second tap changes nothing
    assert room.buyer_reveal_at == first_at and len(_msgs(room)) == 1
    brk.logout(client)

    brk.login(client, seller)
    html = _html(client.get(_url(room)))
    assert "The buyer agreed" in html and "Agree to share who I am" in html
    assert_hidden(html, buyer)
    client.post(_url(room, "/reveal"))
    assert room.revealed and room.stage == "revealed"
    assert [m.body for m in _msgs(room)][-2:] == [f"Seller {seller.handle} agreed to share who they are.",
                                                 rooms_view.BOTH_REVEALED]
    assert len(_notes(buyer)) == 1
    html = _html(client.get(_url(room)))
    assert_shown(html, buyer)
    assert f"{seller.display_name} (you)" in html and seller.company in html
    assert 'id="docs"' in html and "Agree to share who I am" not in html
    assert 'class="on" aria-current="step">Identities shared<' in html
    brk.logout(client)

    brk.login(client, buyer)
    assert_shown(_html(client.get(_url(room))), seller)


def _reveal_card(html):
    return html.split('id="reveal"', 1)[1].split("</section>", 1)[0]


def test_reveal_copy_without_a_broker_names_only_the_other_side(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer)
    brk.login(client, seller)
    card = _reveal_card(_html(client.get(_url(room))))
    assert "Names, phones and companies stay hidden until both sides agree.</p>" in card
    assert 'data-confirm="Share your name, phone and company with the buyer once they agree too?"' in card
    assert not re.search(r"\bbroker\b", card)
    html = _html(client.post(_url(room, "/reveal"), follow_redirects=True))
    assert "Thanks. Names show as soon as the other side agrees too." in html
    assert "You agreed. Names show as soon as the buyer agrees too." in html
    assert not re.search(r"\bbroker\b", _reveal_card(html))
    assert "until you both agree to share who you are" in html
    brk.logout(client)
    brk.login(client, buyer)
    html = _html(client.post(_url(room, "/reveal"), follow_redirects=True))
    assert "Both sides agreed. Names and phone numbers are shown below." in html
    assert _msgs(room)[-1].body == rooms_view.BOTH_REVEALED


def test_reveal_copy_names_the_broker_when_the_room_has_one(client, brk):
    seller, buyer = _people(brk)
    broker = brk.member("broker", name="Bea Broker", company="Bea Brokerage Co")
    room = brk.room(brk.listing(seller), buyer, broker=broker)
    brk.login(client, seller)
    html = _html(client.get(_url(room)))
    card = _reveal_card(html)
    assert "stay hidden until both sides agree. Then the buyer and the buyer&#39;s broker see yours.</p>" in card
    assert ('data-confirm="Share your name, phone and company with the buyer and the buyer&#39;s broker once the '
            'buyer agrees too?"') in card
    assert "until the buyer and the seller both agree to share who they are" in html
    html = _html(client.post(_url(room, "/reveal"), follow_redirects=True))
    assert ("Thanks. Your name, phone and company go to the buyer and the buyer&#39;s broker as soon as the "
            "buyer agrees too.") in html
    assert ("You agreed. Your name, phone and company go to the buyer and the buyer&#39;s broker as soon as the "
            "buyer agrees too.") in _reveal_card(html)
    brk.logout(client)

    brk.login(client, buyer)
    card = _reveal_card(_html(client.get(_url(room))))
    assert "Then the seller and your broker see yours.</p>" in card
    assert ('data-confirm="Share your name, phone and company with the seller and your broker once the seller '
            'agrees too?"') in card
    html = _html(client.post(_url(room, "/reveal"), follow_redirects=True))
    assert ("Both sides agreed. You, the seller and your broker now see each other&#39;s names, phone numbers "
            "and companies.") in html
    assert _msgs(room)[-1].body == rooms_view.BOTH_REVEALED_WITH_BROKER
    assert "the buyer's broker" in rooms_view.BOTH_REVEALED_WITH_BROKER and "you both" not in _msgs(room)[-1].body
    brk.logout(client)

    # What the copy promised: the broker now has the seller's name, phone and company.
    brk.login(client, broker)
    assert_shown(_html(client.get(_url(room))), seller)


def test_interest_flash_names_the_broker_when_one_joins(client, brk):
    seller, buyer = _people(brk)
    broker = brk.member("broker", name="Bea Broker")
    buyer.invited_by_id = broker.id
    db.session.commit()
    listing = brk.listing(seller)
    _share(listing, broker, buyer)
    brk.login(client, buyer)
    html = _html(client.post(f"/brokerage/deals/{listing.ref}/interest", follow_redirects=True))
    assert _rooms()[0].broker_id == broker.id
    assert ("Names stay hidden until you and the seller both agree. Then the seller and your broker see "
            "yours.") in html
    other = brk.listing(seller)
    html = _html(client.post(f"/brokerage/deals/{other.ref}/interest", follow_redirects=True))
    assert "Names stay hidden until you both agree." in html  # no share from the broker: no broker


def test_reveal_from_negotiating_moves_to_revealed(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer, stage="negotiating")
    room.seller_reveal_at = utcnow()
    db.session.commit()
    brk.login(client, buyer)
    client.post(_url(room, "/reveal"))
    assert room.revealed and room.stage == "revealed"


def test_reveal_refused_for_broker_and_manager(client, brk):
    seller, buyer = _people(brk)
    broker = brk.member("broker")
    room = brk.room(brk.listing(seller), buyer, broker=broker)
    for who in (broker, brk.manager()):
        brk.login(client, who)
        assert client.post(_url(room, "/reveal")).status_code == 403
        brk.logout(client)
    assert room.buyer_reveal_at is None and room.seller_reveal_at is None and _msgs(room) == []


def test_reveal_refused_when_declined(client, brk):
    seller, buyer = _people(brk)
    room = brk.room(brk.listing(seller), buyer, stage="declined")
    brk.login(client, buyer)
    r = client.post(_url(room, "/reveal"), follow_redirects=True)
    assert "This inquiry was declined, so names stay hidden." in _html(r)
    assert room.buyer_reveal_at is None and _msgs(room) == [] and _notes(seller) == []


# --- stage moves ---------------------------------------------------------------------------------------
ALLOWED = [
    ("seller", "inquiry", "declined", "active", "declined this inquiry"),
    ("seller", "negotiating", "declined", "active", "declined this inquiry"),
    ("manager", "inquiry", "declined", "active", "declined this inquiry"),
    ("manager", "negotiating", "declined", "active", "declined this inquiry"),
    ("buyer", "revealed", "contract", "under_contract", "moved the deal to contract"),
    ("seller", "revealed", "contract", "under_contract", "moved the deal to contract"),
    ("manager", "revealed", "contract", "under_contract", "moved the deal to contract"),
    ("seller", "contract", "closed", "closed", "marked the deal closed"),
    ("manager", "contract", "closed", "closed", "marked the deal closed"),
]


def _stage_room(brk, start):
    seller, buyer = _people(brk)
    broker = brk.member("broker")
    mgr = brk.manager()
    listing = brk.listing(seller)
    room = brk.room(listing, buyer, broker=broker, stage=start, revealed=start in ("revealed", "contract", "closed"))
    return dict(seller=seller, buyer=buyer, broker=broker, manager=mgr), listing, room


@pytest.mark.parametrize("actor, start, target, listing_status, words", ALLOWED)
def test_allowed_stage_moves(client, brk, actor, start, target, listing_status, words):
    people, listing, room = _stage_room(brk, start)
    who = people[actor]
    brk.login(client, who)
    page = _html(client.get(_url(room)))
    assert f'name="stage" value="{target}"' in page
    r = client.post(_url(room, "/stage"), data={"stage": target})
    assert r.status_code == 302 and r.headers["Location"].endswith(_url(room))
    assert room.stage == target and listing.status == listing_status
    [msg] = _msgs(room)
    assert msg.kind == "system" and words in msg.body
    assert msg.body.startswith("The brokerage" if actor == "manager" else ("Seller " if actor == "seller" else "Buyer "))
    for name in ("seller", "buyer", "broker"):
        assert len(_notes(people[name])) == (0 if name == actor else 1), name
    assert words in _html(client.get(_url(room)))


REFUSED = [
    ("buyer", "inquiry", "declined"), ("broker", "inquiry", "declined"), ("buyer", "negotiating", "declined"),
    ("seller", "inquiry", "contract"), ("seller", "inquiry", "revealed"), ("seller", "inquiry", "negotiating"),
    ("manager", "inquiry", "closed"), ("seller", "revealed", "declined"), ("broker", "revealed", "contract"),
    ("manager", "revealed", "closed"), ("buyer", "contract", "closed"), ("broker", "contract", "closed"),
    ("seller", "contract", "declined"), ("seller", "contract", "revealed"), ("seller", "closed", "contract"),
    ("manager", "closed", "contract"), ("seller", "declined", "inquiry"), ("manager", "declined", "negotiating"),
    ("seller", "inquiry", "bogus"), ("seller", "inquiry", ""), ("manager", "revealed", "revealed"),
]


@pytest.mark.parametrize("actor, start, target", REFUSED)
def test_other_stage_moves_are_400(client, brk, actor, start, target):
    people, listing, room = _stage_room(brk, start)
    brk.login(client, people[actor])
    assert client.post(_url(room, "/stage"), data={"stage": target}).status_code == 400
    assert room.stage == start and listing.status == "active" and _msgs(room) == []


def test_no_stage_buttons_for_the_wrong_people(client, brk):
    people, _, room = _stage_room(brk, "inquiry")
    for name in ("buyer", "broker"):
        brk.login(client, people[name])
        assert 'name="stage"' not in _html(client.get(_url(room)))
        brk.logout(client)
