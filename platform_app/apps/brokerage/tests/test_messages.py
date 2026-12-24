"""Messages slice: one list of direct texts and deal rooms, "To:" picker, iPhone-style chat, send,
poll, receipts and the deal-room restyle. Phones are fictional (brk.phone())."""
import datetime as dt
import re
from urllib.parse import quote

import pytest

from platform_app.apps.brokerage import access, queries
from platform_app.apps.brokerage.models.contact import Contact
from platform_app.apps.brokerage.models.member import Member
from platform_app.apps.brokerage.models.thread import Thread, ThreadMessage
from platform_app.apps.brokerage.views import messages as messages_view
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

LIVE = {"X-Requested-With": "brk-live"}
INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>")
INLINE_HANDLER = re.compile(r"\son[a-z]+\s*=", re.I)


# --- helpers ----------------------------------------------------------------------------------
def _html(r):
    return r.get_data(as_text=True)


def _contact(owner, other, name=None):
    db.session.add(Contact(workspace_id=owner.workspace_id, owner_id=owner.id, name=name or other.display_name,
                           phone_e164=other.phone_e164))
    db.session.commit()


def _pair(brk):
    """A broker and a buyer who know each other (the buyer is in the broker's contacts)."""
    broker = brk.member("broker", name="Bea Broker", company="Bea Brokerage Inc")
    buyer = brk.member("buyer", name="Bruno Buyer", company="Shadowgrid Partners")
    _contact(broker, buyer)
    return broker, buyer


def _thread(a, b):
    t = queries.thread_between(a, b, create=True)
    db.session.commit()
    return t


def _text(t, sender, body="Hello", when=None, token=None):
    when = when or utcnow()
    msg = ThreadMessage(workspace_id=t.workspace_id, thread_id=t.id, sender_id=sender.id, body=body,
                        client_token=token, created_at=when)
    t.last_message_at = when
    db.session.add(msg)
    db.session.commit()
    return msg


def _texts(t):
    return db.session.execute(
        db.select(ThreadMessage).filter_by(thread_id=t.id).order_by(ThreadMessage.id)).scalars().all()


def _threads():
    return db.session.execute(db.select(Thread).order_by(Thread.id)).scalars().all()


def _row(html, key):
    m = re.search(r'<li[^>]*><a class="brk-conv[^"]*" href="[^"]*" data-conv="%s">(.*?)</a></li>' % key, html, re.S)
    assert m, f"{key} is not in the list"
    return m.group(1)


def _identity(m):
    return [m.display_name, m.phone_e164, m.phone_e164[2:], access.format_phone(m.phone_e164)] + (
        [m.company] if m.company else [])


def assert_clean(html):
    assert not INLINE_SCRIPT.search(html), "inline <script> found"
    assert not INLINE_HANDLER.search(html), "inline event handler found"


def _send(client, t, body="Hi", live=False, **form):
    form.setdefault("body", body)
    return client.post(f"/brokerage/t/{t.id}/send", data=form, headers=LIVE if live else {})


# --- the Messages list --------------------------------------------------------------------------
def test_list_merges_threads_and_rooms_newest_first_with_unread_dots(client, brk):
    broker, buyer = _pair(brk)
    seller = brk.member("seller", name="Sally Quietseller", company="Hushwater Energy LLC")
    listing = brk.listing(seller)
    room = brk.room(listing, buyer)
    old_room = brk.room(brk.listing(seller), buyer)
    t = _thread(buyer, broker)
    now = utcnow()
    _text(t, broker, "Thread hello", when=now - dt.timedelta(minutes=5))
    brk.message(room, seller, "Room is newest")
    old_room.created_at = old_room.last_message_at = now - dt.timedelta(days=3)
    db.session.commit()
    brk.login(client, buyer)
    r = client.get("/brokerage/messages")
    html = _html(r)
    assert r.status_code == 200 and 'class="brk-large-title">Messages<' in html
    assert 'href="/brokerage/messages/new"' in html and 'aria-label="New message"' in html
    assert html.index(f'data-conv="r{room.id}"') < html.index(f'data-conv="t{t.id}"') < html.index(
        f'data-conv="r{old_room.id}"')
    room_row, thread_row = _row(html, f"r{room.id}"), _row(html, f"t{t.id}")
    assert f"Seller {seller.handle}" in room_row and listing.ref in room_row and "&#9670;" in room_row
    assert "Room is newest" in room_row and "data-unread" in room_row
    assert "Bea Broker" in thread_row and ">BB<" in thread_row and "Thread hello" in thread_row
    assert "data-unread" in thread_row and messages_view.when_short(t.last_message_at) in thread_row
    for bit in _identity(seller):
        assert bit not in html
    assert_clean(html)
    client.get(f"/brokerage/t/{t.id}")
    thread_row = _row(_html(client.get("/brokerage/messages")), f"t{t.id}")
    assert "data-unread" not in thread_row


def test_list_room_names_follow_the_reveal(client, brk):
    broker, buyer = _pair(brk)
    seller = brk.member("seller", name="Sally Quietseller", company="Hushwater Energy LLC")
    room = brk.room(brk.listing(seller), buyer, broker=broker)
    brk.login(client, buyer)
    row = _row(_html(client.get("/brokerage/messages")), f"r{room.id}")
    assert f"Seller {seller.handle}" in row and "Sally" not in row
    brk.logout(client)
    brk.login(client, broker)  # the broker sees both sides, still anonymous
    row = _row(_html(client.get("/brokerage/messages")), f"r{room.id}")
    assert f"Seller {seller.handle} \u00b7 Buyer {buyer.handle}" in row and "Bruno" not in row
    room.buyer_reveal_at = room.seller_reveal_at = utcnow()
    db.session.commit()
    brk.logout(client)
    brk.login(client, buyer)
    assert "Sally Quietseller" in _row(_html(client.get("/brokerage/messages")), f"r{room.id}")


def test_list_preview_is_cut_and_escaped(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    _text(t, broker, "<b>abcdefghij</b>" + "x" * 80)
    brk.login(client, buyer)
    row = _row(_html(client.get("/brokerage/messages")), f"t{t.id}")
    assert "&lt;b&gt;abcdefghij&lt;/b&gt;" in row and "<b>abcdefghij" not in row
    text = "<b>abcdefghij</b>" + "x" * 80
    assert (text[:59] + "\u2026").replace("<", "&lt;").replace(">", "&gt;") in row


def test_list_search_by_name_and_ref(client, brk):
    broker, buyer = _pair(brk)
    other = brk.member("broker", name="Olive Otherbroker")
    _contact(other, buyer)
    seller = brk.member("seller")
    listing = brk.listing(seller)
    room = brk.room(listing, buyer)
    t1, t2 = _thread(buyer, broker), _thread(buyer, other)
    _text(t1, broker, "from Bea")
    _text(t2, other, "from Olive")
    brk.login(client, buyer)
    html = _html(client.get("/brokerage/messages?q=olive"))
    assert f'data-conv="t{t2.id}"' in html and f'data-conv="t{t1.id}"' not in html
    assert f'data-conv="r{room.id}"' not in html and 'value="olive"' in html
    html = _html(client.get(f"/brokerage/messages?q={listing.ref[2:].lower()}"))
    assert f'data-conv="r{room.id}"' in html and f'data-conv="t{t1.id}"' not in html
    html = _html(client.get("/brokerage/messages?q=%25"))  # LIKE wildcards are plain text
    assert "data-conv=" not in html and "Nothing matches" in html


def test_list_hides_threads_without_texts(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    brk.login(client, buyer)
    assert f'data-conv="t{t.id}"' not in _html(client.get("/brokerage/messages"))
    _text(t, broker, "now it shows")
    assert f'data-conv="t{t.id}"' in _html(client.get("/brokerage/messages"))


def test_list_empty_state(client, brk):
    brk.login(client, brk.member("buyer"))
    html = _html(client.get("/brokerage/messages"))
    assert "No messages yet." in html and 'href="/brokerage/messages/new"' in html and "New message" in html


def test_manager_list_links_to_all_rooms(client, brk):
    brk.login(client, brk.manager())
    assert 'href="/brokerage/inbox?all=1"' in _html(client.get("/brokerage/messages"))


# --- New message: "To:" -------------------------------------------------------------------------
def test_new_message_lists_only_known_active_members(client, brk):
    broker, buyer = _pair(brk)
    gone = brk.member("seller", name="Gina Gone", status="disabled")
    _contact(broker, gone)
    stranger = brk.member("buyer", name="Sam Stranger")
    mgr = brk.manager(name="Morgan Manager")
    brk.login(client, broker)
    r = client.get("/brokerage/messages/new")
    html = _html(r)
    assert r.status_code == 200 and "To:" in html
    assert f'href="/brokerage/messages/to/{buyer.id}"' in html and "Bruno Buyer" in html
    assert "Buyer · Shadowgrid Partners" in html
    assert f'href="/brokerage/messages/to/{mgr.id}"' in html and "Morgan Manager" in html
    assert "Gina Gone" not in html and "Sam Stranger" not in html and str(stranger.phone_e164) not in html
    assert "your contacts" in html and "managers" in html
    assert_clean(html)
    html = _html(client.get("/brokerage/messages/new?q=shadow"))
    assert "Bruno Buyer" in html and "Morgan Manager" not in html


# --- message_to ------------------------------------------------------------------------------
def test_message_to_makes_one_thread_per_pair(client, brk):
    broker, buyer = _pair(brk)
    brk.login(client, broker)
    r = client.get(f"/brokerage/messages/to/{buyer.id}")
    [t] = _threads()
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/brokerage/t/{t.id}")
    assert t.created_by_id == broker.id and {t.member_a_id, t.member_b_id} == {broker.id, buyer.id}
    assert client.get(f"/brokerage/messages/to/{buyer.id}").headers["Location"].endswith(f"/brokerage/t/{t.id}")
    brk.logout(client)
    brk.login(client, buyer)
    assert client.get(f"/brokerage/messages/to/{broker.id}").headers["Location"].endswith(f"/brokerage/t/{t.id}")
    assert len(_threads()) == 1


def test_message_to_404s(client, brk, make_workspace, make_user):
    broker, buyer = _pair(brk)
    stranger = brk.member("buyer")
    gone = brk.member("buyer", status="disabled")
    _contact(broker, gone)
    ws = make_workspace("elsewhere")
    user = make_user("outside@test.local", "member", workspace=ws)
    outsider = Member(workspace_id=ws.id, user_id=user.id, phone_e164=brk.phone(), pin_hash="x",
                      display_name="Outside Person", handle="ZZZZ", role="buyer")
    db.session.add(outsider)
    db.session.commit()
    brk.login(client, broker)
    for member_id in (stranger.id, gone.id, outsider.id, broker.id, 999999, 2**31, 2**40):
        assert client.get(f"/brokerage/messages/to/{member_id}").status_code == 404, member_id
    assert _threads() == []


def test_message_to_race_lands_in_the_existing_thread(client, brk, monkeypatch):
    broker, buyer = _pair(brk)
    existing = _thread(broker, buyer)
    real, calls = queries.thread_between, []

    def first_miss(member, other, create=False):
        calls.append(create)
        if len(calls) == 1:
            dup = Thread(workspace_id=member.workspace_id, member_a_id=existing.member_a_id,
                         member_b_id=existing.member_b_id)
            db.session.add(dup)
            db.session.flush()
            return dup
        return real(member, other, create)

    monkeypatch.setattr(queries, "thread_between", first_miss)
    brk.login(client, broker)
    r = client.get(f"/brokerage/messages/to/{buyer.id}")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/brokerage/t/{existing.id}")
    assert len(_threads()) == 1


# --- the chat page ----------------------------------------------------------------------------
def test_thread_page_marks_read_and_shows_receipts(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    first = _text(t, broker, "Are you free at 3?")
    brk.login(client, broker)
    html = _html(client.get(f"/brokerage/t/{t.id}"))
    assert '<p class="brk-receipt" data-receipt>Delivered</p>' in html
    brk.logout(client)
    assert queries.unread_thread_ids(buyer) == {t.id}
    brk.login(client, buyer)
    r = client.get(f"/brokerage/t/{t.id}")
    html = _html(r)
    assert r.status_code == 200 and queries.unread_thread_ids(buyer) == set()
    assert f'id="m{first.id}" data-msg="{first.id}"' in html and "brk-m theirs" in html
    assert "Are you free at 3?" in html and "Bea Broker" in html and "Bea Brokerage Inc" in html
    assert f'href="tel:{broker.phone_e164}"' in html and f'href="sms:{broker.phone_e164}' in html
    assert 'data-receipt hidden' in html  # nothing of mine yet
    brk.logout(client)
    brk.login(client, broker)
    html = _html(client.get(f"/brokerage/t/{t.id}"))
    assert re.search(r'<p class="brk-receipt" data-receipt>Read \d{1,2}:\d\d [AP]M</p>', html)


def test_thread_title_has_no_name(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    brk.login(client, buyer)
    html = _html(client.get(f"/brokerage/t/{t.id}"))
    assert re.search(r"<title>(.*?)</title>", html, re.S).group(1) == "Messages · Counterparty"
    assert "Bea Broker" in html  # still named on the page itself


def test_composer_note_says_what_the_other_person_sees(client, brk):
    mgr = brk.manager(name="Max Manager")
    buyer = brk.member("buyer", name="Bruno Buyer")
    t = _thread(mgr, buyer)
    brk.login(client, mgr)
    # A buyer with no other link to a manager sees the manager's name, not phone or company.
    assert not queries.may_see_details(buyer, mgr)
    html = _html(client.get(f"/brokerage/t/{t.id}"))
    assert "<small>Bruno Buyer sees your name in this chat.</small>" in html
    brk.logout(client)
    brk.login(client, buyer)
    html = _html(client.get(f"/brokerage/t/{t.id}"))
    assert "<small>Max Manager sees your name in this chat, and your phone and company.</small>" in html
    brk.logout(client)
    buyer.status = "disabled"
    db.session.commit()
    brk.login(client, mgr)
    html = _html(client.get(f"/brokerage/t/{t.id}"))
    assert "This account is paused" in html and "data-name-note" not in html  # nothing can be sent


def test_composer_note_with_contacts_on_both_sides(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    for me, other in ((broker, buyer), (buyer, broker)):
        brk.login(client, me)
        html = _html(client.get(f"/brokerage/t/{t.id}"))
        assert f"<small>{other.display_name} sees your name in this chat, and your phone and company.</small>" in html
        brk.logout(client)


def test_thread_page_layout(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    brk.login(client, buyer)
    html = _html(client.get(f"/brokerage/t/{t.id}"))
    assert re.search(r'<body class="brk brk-signed-in brk-chat-page">', html)
    assert "brk-chat.css" in html and "brk-live.js" in html
    assert f'data-chat-poll-url="/brokerage/t/{t.id}/poll"' in html
    assert f'data-chat-send-url="/brokerage/t/{t.id}/send"' in html
    assert 'href="/brokerage/messages"' in html and 'aria-label="Back to Messages"' in html
    assert 'placeholder="Text Message"' in html and 'name="client_token"' in html and 'name="csrf_token"' in html
    assert 'class="brk-send" type="submit" aria-label="Send"' in html
    assert "No messages yet." in html and "This account is paused" not in html
    assert_clean(html)


def test_bubbles_group_runs_and_time_lines(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    base = utcnow() - dt.timedelta(hours=2)
    a = _text(t, broker, "one", when=base)
    b = _text(t, broker, "two", when=base + dt.timedelta(seconds=60))         # same run
    c = _text(t, buyer, "three", when=base + dt.timedelta(seconds=90))        # other sender
    d = _text(t, buyer, "four", when=base + dt.timedelta(minutes=40))         # long pause
    brk.login(client, buyer)
    html = _html(client.get(f"/brokerage/t/{t.id}"))

    def row(m):
        return re.search(r'<div class="([^"]*)" id="m%d"' % m.id, html).group(1)

    assert row(a) == "brk-m theirs" and row(b) == "brk-m theirs cont"
    assert row(c) == "brk-m mine" and row(d) == "brk-m mine"
    lines = re.findall(r'<p class="brk-when">([^<]+)</p>', html)
    assert lines == [messages_view.when_long(a.created_at), messages_view.when_long(d.created_at)]


def test_links_are_escaped_then_linked(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    _text(t, broker, 'See https://example.com/a?b=1&c=2. <script>x()</script> javascript:alert(1) '
                     'http://bad.example/"onmouseover="x')
    brk.login(client, buyer)
    html = _html(client.get(f"/brokerage/t/{t.id}"))
    assert ('<a href="https://example.com/a?b=1&amp;c=2" rel="noopener noreferrer" target="_blank">'
            'https://example.com/a?b=1&amp;c=2</a>.') in html
    assert "<script>x()" not in html and "&lt;script&gt;x()&lt;/script&gt;" in html
    assert 'href="javascript' not in html
    assert '<a href="http://bad.example/" rel="noopener noreferrer" target="_blank">' in html
    assert '"onmouseover' not in html
    assert_clean(html)


def test_load_earlier(client, brk, monkeypatch):
    monkeypatch.setattr(messages_view, "SHOWN", 3)
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    msgs = [_text(t, broker, f"note-{n}") for n in range(1, 6)]
    brk.login(client, buyer)
    html = _html(client.get(f"/brokerage/t/{t.id}"))
    assert "note-1" not in html and "note-2" not in html and "note-3" in html and "note-5" in html
    link = f'href="/brokerage/t/{t.id}?before={msgs[2].id}#m{msgs[2].id}"'
    assert link in html and "Load earlier messages" in html
    html = _html(client.get(f"/brokerage/t/{t.id}?before={msgs[2].id}"))
    assert all(f"note-{n}" in html for n in range(1, 6)) and "Load earlier messages" not in html
    assert html.index("note-1") < html.index("note-5")


def test_paused_account_reads_but_cannot_send(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    _text(t, buyer, "Last words")
    buyer.status = "disabled"
    db.session.commit()
    brk.login(client, broker)
    html = _html(client.get(f"/brokerage/t/{t.id}"))
    assert "This account is paused" in html and 'name="body"' not in html and "Last words" in html
    r = _send(client, t, "Hello?", live=True)
    assert r.status_code == 409 and "paused" in _html(r)
    r = _send(client, t, "Hello?")
    assert r.status_code == 302
    assert len(_texts(t)) == 1


# --- sending --------------------------------------------------------------------------------------
def test_plain_post_redirects_and_stores(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    brk.login(client, buyer)
    r = _send(client, t, "  Call me at (415) 555-0199 or pat@example.com  ")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/brokerage/t/{t.id}#compose")
    [msg] = _texts(t)
    assert msg.body == "Call me at (415) 555-0199 or pat@example.com"  # contact details are fine here
    assert msg.sender_id == buyer.id and t.last_message_at == msg.created_at
    assert t.read_at_for(buyer) == msg.created_at and queries.unread_thread_ids(broker) == {t.id}
    html = _html(client.get(f"/brokerage/t/{t.id}"))
    assert "brk-m mine" in html and "Delivered" in html


def test_live_send_returns_bubbles_and_last_id(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    earlier = _text(t, broker, "Earlier from broker")
    brk.login(client, buyer)
    r = _send(client, t, "Sent live", live=True, client_token="tok-12345678", after=str(earlier.id))
    html = _html(r)
    [_, msg] = _texts(t)
    assert r.status_code == 200 and r.headers["X-Last-Id"] == str(msg.id)
    assert r.headers["X-Receipt"] == "Delivered" and r.headers["Cache-Control"] == "no-store"
    assert "<html" not in html.lower() and "Sent live" in html and "Earlier from broker" not in html
    assert f'data-msg="{msg.id}"' in html and 'data-token="tok-12345678"' in html and "brk-m mine" in html
    # a text from the other side that arrived meanwhile comes back with mine, in order
    theirs = _text(t, broker, "Meanwhile")
    r = _send(client, t, "Second", live=True, client_token="tok-abcdefgh", after=str(msg.id))
    html = _html(r)
    assert html.index("Meanwhile") < html.index("Second") and f'data-msg="{theirs.id}"' in html


@pytest.mark.parametrize("body, error", [("", "Write a message first."), ("   ", "Write a message first."),
                                         ("x" * 2001, "Keep texts under 2,000 characters.")])
def test_empty_or_too_long_refused(client, brk, body, error):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    brk.login(client, buyer)
    r = _send(client, t, body, live=True)
    assert r.status_code == 400 and _html(r) == error and r.headers["Content-Type"].startswith("text/plain")
    r = client.post(f"/brokerage/t/{t.id}/send", data={"body": body}, follow_redirects=True)
    assert error in _html(r)
    assert _texts(t) == []


def test_longest_text_is_accepted(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    brk.login(client, buyer)
    assert _send(client, t, "y" * 2000, live=True).status_code == 200
    assert len(_texts(t)[0].body) == 2000


def test_rate_limit(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    other = _thread(buyer, brk.manager())
    now = utcnow()
    for n in range(29):  # texts in any of my threads count
        _text(other if n % 2 else t, buyer, f"burst {n}", when=now - dt.timedelta(seconds=30))
    _text(t, buyer, "old one", when=now - dt.timedelta(seconds=90))
    brk.login(client, buyer)
    assert _send(client, t, "number 30", live=True).status_code == 200
    r = _send(client, t, "number 31", live=True)
    assert r.status_code == 429 and "Wait a minute" in _html(r)
    assert "number 31" not in [m.body for m in _texts(t)]


def test_client_token_makes_sends_idempotent(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    brk.login(client, buyer)
    first = _send(client, t, "Only once", live=True, client_token="same-token-1")
    second = _send(client, t, "Only once", live=True, client_token="same-token-1")
    third = _send(client, t, "Only once", client_token="same-token-1")
    [msg] = _texts(t)
    assert first.status_code == second.status_code == 200 and third.status_code == 302
    assert first.headers["X-Last-Id"] == second.headers["X-Last-Id"] == str(msg.id)
    assert f'data-msg="{msg.id}"' in _html(second)
    _send(client, t, "Two", live=True, client_token="other-token-2")
    assert len(_texts(t)) == 2


def test_client_token_of_the_other_person_is_not_reused(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    _text(t, broker, "Theirs", token="shared-token-9")
    brk.login(client, buyer)
    r = _send(client, t, "Mine", live=True, client_token="shared-token-9")
    assert r.status_code == 200 and "Mine" in _html(r)
    theirs, mine = _texts(t)
    assert theirs.client_token == "shared-token-9" and mine.client_token is None and mine.sender_id == buyer.id


def test_client_token_race_returns_the_stored_text(client, brk, monkeypatch):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    stored = _text(t, buyer, "First copy", token="race-token-1")
    real, calls = messages_view._with_token, []

    def first_miss(thread, token):
        calls.append(token)
        return None if len(calls) == 1 else real(thread, token)

    monkeypatch.setattr(messages_view, "_with_token", first_miss)
    brk.login(client, buyer)
    r = _send(client, t, "First copy", live=True, client_token="race-token-1")
    assert r.status_code == 200 and r.headers["X-Last-Id"] == str(stored.id) and len(calls) == 2
    assert [m.id for m in _texts(t)] == [stored.id]


# --- polling ---------------------------------------------------------------------------------------
def test_poll(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    first = _text(t, broker, "one")
    brk.login(client, buyer)
    client.get(f"/brokerage/t/{t.id}")
    url = f"/brokerage/t/{t.id}/poll"
    r = client.get(f"{url}?after={first.id}&receipt=")
    assert r.status_code == 204 and r.data == b"" and r.headers["Cache-Control"] == "no-store"
    assert client.get(f"{url}?after={first.id}").status_code == 204
    second = _text(t, broker, "two")
    assert queries.unread_thread_ids(buyer) == {t.id}
    r = client.get(f"{url}?after={first.id}&receipt=")
    html = _html(r)
    assert r.status_code == 200 and "two" in html and ">one<" not in html and "<html" not in html.lower()
    assert r.headers["X-Last-Id"] == str(second.id) and r.headers["X-Receipt"] == ""
    assert r.headers["Cache-Control"] == "no-store"
    assert queries.unread_thread_ids(buyer) == set()  # the poll marks it read
    # my text: "Delivered" until the broker opens the thread, then "Read <time>"
    mine = _text(t, buyer, "three")
    r = client.get(f"{url}?after={second.id}&receipt=")
    assert r.status_code == 200 and r.headers["X-Receipt"] == "Delivered" and r.headers["X-Last-Id"] == str(mine.id)
    assert client.get(f"{url}?after={mine.id}&receipt=Delivered").status_code == 204
    t.mark_read(broker)
    db.session.commit()
    r = client.get(f"{url}?after={mine.id}&receipt=Delivered")
    assert r.status_code == 200 and r.headers["X-Receipt"].startswith("Read ") and _html(r).strip() == ""
    assert r.headers["X-Last-Id"] == str(mine.id)
    assert client.get(f"{url}?after={mine.id}&receipt={quote(r.headers['X-Receipt'])}").status_code == 204


def test_poll_with_junk_after_returns_the_latest(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    _text(t, broker, "hello there")
    brk.login(client, buyer)
    for after in ("junk", "-1", "99999999999999", "%C2%B2", "3.5"):
        r = client.get(f"/brokerage/t/{t.id}/poll?after={after}")
        assert r.status_code == 200 and "hello there" in _html(r), after


@pytest.mark.parametrize("role", ["buyer", "seller", "broker"])
def test_non_party_gets_404_everywhere(client, brk, role):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    _text(t, broker, "private words")
    intruder = brk.member(role)
    _contact(broker, intruder)  # knowing one of them is not enough
    brk.login(client, intruder)
    assert client.get(f"/brokerage/t/{t.id}").status_code == 404
    assert client.get(f"/brokerage/t/{t.id}/poll?after=0").status_code == 404
    assert _send(client, t, "let me in").status_code == 404
    assert _send(client, t, "let me in", live=True).status_code == 404
    for missing in (999999, 2**31):
        assert client.get(f"/brokerage/t/{missing}").status_code == 404
    assert len(_texts(t)) == 1


def test_manager_is_not_a_party_of_other_threads(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    brk.login(client, brk.manager())
    assert client.get(f"/brokerage/t/{t.id}").status_code == 404


def test_signed_out_goes_to_brokerage_login(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    for method, url in [("get", "/brokerage/messages"), ("get", "/brokerage/messages/new"),
                        ("get", f"/brokerage/messages/to/{buyer.id}"), ("get", f"/brokerage/t/{t.id}"),
                        ("get", f"/brokerage/t/{t.id}/poll"), ("post", f"/brokerage/t/{t.id}/send"),
                        ("get", "/brokerage/unread")]:
        r = getattr(client, method)(url)
        assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"], url


def test_unread_endpoint(client, brk):
    broker, buyer = _pair(brk)
    t = _thread(broker, buyer)
    _text(t, broker, "ping")
    brk.login(client, buyer)
    r = client.get("/brokerage/unread")
    assert r.get_json() == {"unread": 1} and r.headers["Cache-Control"] == "no-store"


# --- no inline code on any messages page --------------------------------------------------------------
def test_no_inline_scripts_or_handlers(client, brk):
    broker, buyer = _pair(brk)
    seller = brk.member("seller")
    room = brk.room(brk.listing(seller), buyer)
    brk.message(room, seller, "hi")
    t = _thread(broker, buyer)
    _text(t, broker, "See you at the site visit")
    brk.login(client, buyer)
    pages = ["/brokerage/messages", "/brokerage/messages?q=b", "/brokerage/messages/new", f"/brokerage/t/{t.id}",
             f"/brokerage/rooms/{room.id}"]
    for url in pages:
        html = _html(client.get(url))
        assert not INLINE_SCRIPT.search(html), url
        assert not INLINE_HANDLER.search(html), url
        assert 'src="/brokerage/static/brk-live.js"' in html and 'data-unread-url="/brokerage/unread"' in html


def test_live_script_is_a_plain_file(app):
    import os
    path = os.path.join(os.path.dirname(messages_view.__file__), os.pardir, "static", "brk-live.js")
    with open(path, encoding="utf-8") as fh:
        js = fh.read()
    for needed in ("data-unread-url", "data-chat-poll-url", "data-chat-send-url", "X-CSRFToken", "brk-live",
                   "randomUUID", "Not delivered. Tap to retry.", "visibilitychange", "htmx:beforeRequest"):
        assert needed in js, needed
    assert "eval(" not in js and "new Function" not in js and "\u2014" not in js and "\u2013" not in js


# --- the deal room restyle -----------------------------------------------------------------------------
def test_room_uses_the_live_poller_and_bubbles(client, brk):
    broker, buyer = _pair(brk)
    seller = brk.member("seller", name="Sally Quietseller")
    room = brk.room(brk.listing(seller), buyer)
    brk.message(room, seller, "first")
    brk.message(room, seller, "second")
    brk.login(client, buyer)
    html = _html(client.get(f"/brokerage/rooms/{room.id}"))
    assert f'data-chat-poll-url="/brokerage/rooms/{room.id}/messages" data-chat-mode="replace"' in html
    assert "brk-chat.css" in html and "data-chat-compose" in html and 'aria-label="Send"' in html
    assert 'class="brk-m theirs"' in html and 'class="brk-m theirs cont"' in html
    assert html.count('<p class="brk-when">') == 1 and "Sally" not in html
    assert f'<span class="who">Seller {seller.handle}</span>first' in html


# --- buttons elsewhere -----------------------------------------------------------------------------------
def test_contacts_show_message_only_for_textable_members(client, brk):
    broker = brk.member("broker")
    active = brk.member("buyer", name="Real Member Name")
    paused = brk.member("buyer", status="disabled")
    _contact(broker, active, name="My Name For Them")
    _contact(broker, paused, name="Paused Pal")
    outsider_phone = brk.phone()
    db.session.add(Contact(workspace_id=broker.workspace_id, owner_id=broker.id, name="Not A Member",
                           phone_e164=outsider_phone))
    db.session.commit()
    brk.login(client, broker)
    html = _html(client.get("/brokerage/contacts"))
    assert html.count(">Message</a>") == 1
    assert f'href="/brokerage/messages/to/{active.id}"' in html and f"/messages/to/{paused.id}" not in html
    row = html.split("My Name For Them", 1)[1].split("</li>")[0]
    assert ">Message</a>" in row and "Real Member Name" not in html
    assert f'href="sms:{outsider_phone}?&amp;body="' in html


def test_member_page_has_a_text_button(client, brk):
    mgr = brk.manager(name="Morgan Manager")
    target = brk.member("seller")
    gone = brk.member("buyer", status="disabled")
    brk.login(client, mgr)
    html = _html(client.get(f"/brokerage/manager/members/{target.id}"))
    assert f'href="/brokerage/messages/to/{target.id}"' in html and ">Text</a>" in html
    assert "/messages/to/" not in _html(client.get(f"/brokerage/manager/members/{gone.id}"))
    assert "/messages/to/" not in _html(client.get(f"/brokerage/manager/members/{mgr.id}"))
    r = client.get(f"/brokerage/messages/to/{target.id}")
    assert r.status_code == 302 and "/brokerage/t/" in r.headers["Location"]


# --- time labels ----------------------------------------------------------------------------------------
def test_time_labels(app):
    app.config["DISPLAY_TZ"] = "America/Los_Angeles"
    now = dt.datetime(2026, 12, 23, 22, 0)  # 2:00 PM in Los Angeles, a Wednesday
    assert messages_view.when_short(dt.datetime(2026, 12, 23, 21, 14), now) == "Today 1:14 PM"
    assert messages_view.when_short(dt.datetime(2026, 12, 22, 20, 0), now) == "Yesterday"
    assert messages_view.when_short(dt.datetime(2026, 12, 20, 20, 0), now) == "Sun"
    assert messages_view.when_short(dt.datetime(2026, 12, 10, 20, 0), now) == "12/10/26"
    assert messages_view.when_long(dt.datetime(2026, 12, 23, 9, 5), now) == "Today 1:05 AM"
    assert messages_view.when_long(dt.datetime(2026, 12, 22, 20, 0), now) == "Yesterday 12:00 PM"
    assert messages_view.when_long(dt.datetime(2026, 12, 20, 20, 0), now) == "Sunday 12:00 PM"
    assert messages_view.when_long(dt.datetime(2026, 12, 10, 20, 0), now) == "Thu, Dec 10 at 12:00 PM"
    assert messages_view.when_long(dt.datetime(2025, 6, 2, 19, 30), now) == "Jun 2, 2025 at 12:30 PM"
