"""cp3: structured negotiation in a deal room (proposals, counters, accept, withdraw, expiry) and
firm or indicative listings. Accepting records terms; it never reveals anyone or executes anything."""
import datetime as dt

import pytest

from platform_app.apps.brokerage.models.proposal import Proposal
from platform_app.apps.brokerage.models.room import Message
from platform_app.core.extensions import db
from platform_app.core.models.alert import Notification
from platform_app.core.utils import utcnow

TERMS = {"quantity": "1,000", "price": "48.25", "price_type": "fixed", "start_date": "2027-01-01",
         "term_months": "12", "shape": "", "firmness": "indicative", "expires_in": "24", "conditions": ""}


@pytest.fixture()
def deal(brk):
    seller = brk.member("seller", name="Olivia Ownername", company="Secretco Energy")
    buyer = brk.member("buyer", name="Bruno Buyername", company="Buyco Power")
    listing = brk.listing(seller)
    room = brk.room(listing, buyer)
    return dict(seller=seller, buyer=buyer, listing=listing, room=room)


def switch(client, brk, member):
    brk.logout(client)
    brk.login(client, member)


def propose(client, room, **kw):
    return client.post(f"/brokerage/rooms/{room.id}/proposals", data={**TERMS, **kw})


def proposals(room):
    return db.session.execute(db.select(Proposal).where(Proposal.room_id == room.id).order_by(Proposal.seq)).scalars().all()


def room_html(client, room):
    r = client.get(f"/brokerage/rooms/{room.id}")
    assert r.status_code == 200
    return r.data.decode()


def test_buyer_puts_terms_forward(client, brk, deal):
    room = deal["room"]
    switch(client, brk, deal["buyer"])
    r = propose(client, room)
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/brokerage/rooms/{room.id}#terms")
    (p,) = proposals(room)
    assert (p.seq, p.side, p.status, p.price, p.quantity, p.quantity_unit) == (1, "buyer", "open", 48.25, 1000.0, "MWh")
    assert p.expires_at is not None and p.firmness == "indicative"
    db.session.refresh(room)
    assert room.stage == "negotiating"
    line = db.session.execute(db.select(Message).where(Message.room_id == room.id)).scalars().one()
    assert line.kind == "proposal" and line.proposal_id == p.id
    note = db.session.execute(db.select(Notification).where(Notification.user_id == deal["seller"].user_id)).scalars().one()
    assert "Proposal" in note.title and "Bruno" not in note.body


def test_card_compares_with_listing_then_previous_and_stays_anonymous(client, brk, deal):
    room = deal["room"]
    switch(client, brk, deal["buyer"])
    propose(client, room, price="48.25")
    switch(client, brk, deal["seller"])
    propose(client, room, price="49.00", quantity="900", firmness="firm", expires_in="4")
    first, second = proposals(room)
    assert first.status == "superseded" and second.status == "open" and second.side == "seller"
    html = room_html(client, room)
    assert 'id="p%d"' % first.id in html and 'id="p%d"' % second.id in html
    assert "Listed $50.00 per MWh" in html            # proposal 1 against the asking terms
    assert "Was $48.25 per MWh" in html and "Was 1,000 MWh" in html   # the counter against proposal 1
    assert "Firm until" in html and "Superseded" in html
    assert "Bruno Buyername" not in html and "Buyco Power" not in html


def test_other_principal_accepts_and_terms_are_recorded_not_revealed(client, brk, deal):
    room = deal["room"]
    switch(client, brk, deal["seller"])
    propose(client, room)
    (p,) = proposals(room)
    r = client.post(f"/brokerage/rooms/{room.id}/proposals/{p.id}/accept")
    assert r.status_code == 403  # the author cannot accept their own terms
    switch(client, brk, deal["buyer"])
    r = client.post(f"/brokerage/rooms/{room.id}/proposals/{p.id}/accept")
    assert r.status_code == 302
    db.session.refresh(p)
    db.session.refresh(room)
    assert p.status == "accepted" and p.responded_by_id == deal["buyer"].id and p.responded_at is not None
    assert not room.revealed and room.stage == "negotiating"
    html = room_html(client, room)
    assert "Terms agreed" in html and "does not execute" in html
    assert "Olivia Ownername" not in html
    # no more terms once agreed
    propose(client, room, price="10")
    assert len(proposals(room)) == 1


def test_broker_and_manager_cannot_propose_or_accept(client, brk, deal):
    broker = brk.member("broker", name="Bea Broker")
    room = brk.room(brk.listing(deal["seller"]), deal["buyer"], broker=broker)
    switch(client, brk, deal["seller"])
    propose(client, room)
    (p,) = proposals(room)
    switch(client, brk, broker)
    assert propose(client, room).status_code == 403
    assert client.post(f"/brokerage/rooms/{room.id}/proposals/{p.id}/accept").status_code == 403
    assert "put terms forward and accept them" in room_html(client, room)
    boss = brk.manager()
    switch(client, brk, boss)
    assert propose(client, room).status_code == 403
    assert client.post(f"/brokerage/rooms/{room.id}/proposals/{p.id}/accept").status_code == 403


def test_strangers_get_404(client, brk, deal):
    room = deal["room"]
    switch(client, brk, deal["seller"])
    propose(client, room)
    (p,) = proposals(room)
    switch(client, brk, brk.member("buyer"))
    assert propose(client, room).status_code == 404
    assert client.post(f"/brokerage/rooms/{room.id}/proposals/{p.id}/accept").status_code == 404


def test_proposal_id_must_belong_to_the_room(client, brk, deal):
    room = deal["room"]
    other_room = brk.room(brk.listing(deal["seller"]), deal["buyer"])
    switch(client, brk, deal["seller"])
    propose(client, other_room)
    (p,) = proposals(other_room)
    switch(client, brk, deal["buyer"])
    assert client.post(f"/brokerage/rooms/{room.id}/proposals/{p.id}/accept").status_code == 404


def test_expired_terms_cannot_be_accepted(client, brk, deal):
    room = deal["room"]
    switch(client, brk, deal["seller"])
    propose(client, room, firmness="firm", expires_in="1")
    (p,) = proposals(room)
    p.expires_at = utcnow() - dt.timedelta(minutes=1)
    db.session.commit()
    switch(client, brk, deal["buyer"])
    client.post(f"/brokerage/rooms/{room.id}/proposals/{p.id}/accept")
    db.session.refresh(p)
    assert p.status == "open"
    assert "Expired" in room_html(client, room)


@pytest.mark.parametrize("kw", [
    dict(firmness="firm", expires_in=""),             # firm needs a time limit
    dict(price="", price_type="fixed"),               # fixed needs a price
    dict(price="nan"), dict(quantity="0"), dict(quantity="-5"), dict(term_months="0"),
    dict(start_date="not-a-date"), dict(shape="weird"), dict(firmness="binding"), dict(expires_in="5"),
    dict(price_type="swap"), dict(conditions="Call me on 415 555 0199"), dict(conditions="x" * 1001),
    dict(price_type="negotiable"), dict(price="", price_type="index"),   # terms carry a price
])
def test_bad_terms_are_refused(client, brk, deal, kw):
    room = deal["room"]
    switch(client, brk, deal["buyer"])
    r = propose(client, room, **kw)
    assert r.status_code == 302
    assert proposals(room) == []


def test_contact_details_allowed_in_conditions_after_reveal(client, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    room = brk.room(brk.listing(seller), buyer, revealed=True)
    switch(client, brk, buyer)
    propose(client, room, conditions="Credit desk: credit@example.com")
    assert len(proposals(room)) == 1


def test_withdraw_by_author_only(client, brk, deal):
    room = deal["room"]
    switch(client, brk, deal["buyer"])
    propose(client, room)
    (p,) = proposals(room)
    switch(client, brk, deal["seller"])
    assert client.post(f"/brokerage/rooms/{room.id}/proposals/{p.id}/withdraw").status_code == 403
    switch(client, brk, deal["buyer"])
    client.post(f"/brokerage/rooms/{room.id}/proposals/{p.id}/withdraw")
    db.session.refresh(p)
    assert p.status == "withdrawn"
    switch(client, brk, deal["seller"])
    client.post(f"/brokerage/rooms/{room.id}/proposals/{p.id}/accept")
    db.session.refresh(p)
    assert p.status == "withdrawn"


def test_closed_room_takes_no_terms(client, brk, deal):
    room = deal["room"]
    room.stage = "declined"
    db.session.commit()
    switch(client, brk, deal["buyer"])
    propose(client, room)
    assert proposals(room) == []


def test_poll_returns_the_card_and_flags_the_change(client, brk, deal):
    room = deal["room"]
    first = brk.message(room, deal["buyer"], "Hello")
    switch(client, brk, deal["seller"])
    propose(client, room, price="47.10")
    r = client.get(f"/brokerage/rooms/{room.id}/messages?after={first.id}")
    body = r.data.decode()
    assert r.status_code == 200 and "<html" not in body
    assert "cp-prop" in body and "$47.10 per MWh" in body and 'id="brk-room-notice"' in body


def test_terms_panel_before_any_proposal_shows_listed_terms_and_form(client, brk, deal):
    switch(client, brk, deal["buyer"])
    html = room_html(client, deal["room"])
    assert "Listed terms" in html and "Put terms forward" in html and 'name="firmness"' in html
    assert "Records, not execution" in html


def test_buyer_listing_firmness_is_shown_only_while_firm(client, brk):
    seller = brk.member("seller")
    firm = brk.listing(seller, firmness="firm", firm_until=utcnow() + dt.timedelta(hours=3))
    lapsed = brk.listing(seller, firmness="firm", firm_until=utcnow() - dt.timedelta(hours=1))
    assert firm.is_firm() and not lapsed.is_firm()
    switch(client, brk, brk.member("buyer"))
    html = client.get("/brokerage/deals").data.decode()
    firm_row = html.split(f">{firm.ref}<")[0].rsplit('class="brk-card brk-deal"', 1)[1]
    lapsed_row = html.split(f">{lapsed.ref}<")[0].rsplit('class="brk-card brk-deal"', 1)[1]
    assert "Firm" in firm_row and "Firm" not in lapsed_row


def test_sample_market_includes_negotiations_and_clear_removes_them(app, brk):
    from platform_app.apps.brokerage import market_seed
    from platform_app.apps.brokerage.models.room import Room
    market_seed.seed_market()
    db.session.commit()
    rows = db.session.execute(db.select(Proposal)).scalars().all()
    assert len(rows) == 6 and {p.status for p in rows} >= {"superseded", "accepted", "open"}
    agreed = [p for p in rows if p.status == "accepted"]
    assert len(agreed) == 1 and agreed[0].room.stage == "contract" and agreed[0].responded_by_id == agreed[0].room.buyer_id
    for p in rows:
        line = db.session.execute(db.select(Message).where(Message.proposal_id == p.id)).scalars().one()
        assert line.kind == "proposal" and line.created_at == p.created_at
        assert p.author_id in (p.room.buyer_id, p.room.seller_id)
    market_seed.clear_samples()
    db.session.commit()
    assert db.session.execute(db.select(db.func.count(Proposal.id))).scalar() == 0
    assert db.session.execute(db.select(db.func.count(Room.id))).scalar() == 0


def test_sample_listing_scope_note_says_it_is_fictional(client, brk):
    seller = brk.member("seller")
    listing = brk.listing(seller, is_sample=True)
    switch(client, brk, brk.member("buyer"))
    html = client.get(f"/brokerage/deals/{listing.ref}").data.decode()
    assert "fictional sample listing" in html and "A seller's stated interest" not in html


def test_overview_says_which_negotiations_need_my_response(client, brk, deal):
    room = deal["room"]
    switch(client, brk, deal["seller"])
    propose(client, room)
    switch(client, brk, deal["buyer"])
    html = client.get("/brokerage/").data.decode()
    assert 'data-attention="1"' in html and "negotiation needs" in html and deal["listing"].ref in html
    switch(client, brk, deal["seller"])
    assert "data-attention" not in client.get("/brokerage/").data.decode()  # waiting on the other side


def test_desk_queues_for_managers(client, brk, deal):
    room = deal["room"]
    switch(client, brk, deal["seller"])
    propose(client, room, firmness="firm", expires_in="4")
    quiet = brk.room(brk.listing(deal["seller"]), brk.member("buyer"))
    quiet.created_at = utcnow() - dt.timedelta(days=2)
    db.session.commit()
    switch(client, brk, brk.manager())
    html = client.get("/brokerage/manager").data.decode()
    assert "Needs attention" in html and "Firm terms expiring within 24 hours" in html
    assert f'href="/brokerage/rooms/{room.id}#p' in html and f'href="/brokerage/rooms/{quiet.id}#messages"' in html
    assert "not matches or trades" in html
    switch(client, brk, deal["buyer"])
    assert client.get("/brokerage/manager").status_code == 403

def test_withdraw_refused_in_a_closed_room_and_panel_after_withdrawal(client, brk, deal):
    room = deal["room"]
    switch(client, brk, deal["buyer"])
    propose(client, room)
    (p,) = proposals(room)
    client.post(f"/brokerage/rooms/{room.id}/proposals/{p.id}/withdraw")
    html = room_html(client, room)
    assert "No terms are open right now" in html and "No open terms" in html and "Nobody has put" not in html
    propose(client, room, price="47.50")
    second = proposals(room)[-1]
    room.stage = "declined"
    db.session.commit()
    client.post(f"/brokerage/rooms/{room.id}/proposals/{second.id}/withdraw")
    db.session.refresh(second)
    assert second.status == "open"


def test_desk_queues_are_capped_sorted_and_quiet_means_no_activity(client, brk):
    from platform_app.apps.brokerage.views.negotiate import QUEUE_SHOWN
    seller = brk.member("seller")
    for i in range(QUEUE_SHOWN + 2):
        room = brk.room(brk.listing(seller), brk.member("buyer"))
        db.session.add(Proposal(workspace_id=room.workspace_id, room_id=room.id, author_id=seller.id, seq=1, side="seller",
                                quantity=10.0, quantity_unit="MWh", price=40.0 + i, price_type="fixed",
                                start_date=dt.date(2027, 1, 1), term_months=12, shape="", firmness="indicative",
                                expires_at=utcnow() + dt.timedelta(hours=10 + i), status="open"))
    busy = brk.room(brk.listing(seller), brk.member("buyer"))
    busy.created_at = utcnow() - dt.timedelta(days=3)
    brk.message(busy, busy.buyer, "Still interested, any news?")
    db.session.commit()
    switch(client, brk, brk.manager())
    html = client.get("/brokerage/manager").data.decode()
    assert "And 2 more in" in html and f'<b class="cp-count">{QUEUE_SHOWN + 2}</b>' in html
    assert f'href="/brokerage/rooms/{busy.id}#messages"' not in html  # recent activity is not quiet
