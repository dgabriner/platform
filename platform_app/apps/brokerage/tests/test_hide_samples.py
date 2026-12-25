"""The Samples switch hides Counterparty sample rows for this browser and leaves them in the database."""
from platform_app.apps.brokerage import queries
from platform_app.apps.brokerage.models.contact import Contact
from platform_app.apps.brokerage.models.listing import Listing
from platform_app.apps.brokerage.models.market import MarketRef
from platform_app.apps.brokerage.models.member import Member
from platform_app.apps.brokerage.models.thread import ThreadMessage
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

BOOK = "/brokerage/deals"
HOME = "/brokerage/"
MARKET = "/brokerage/market"
ME = "/brokerage/me"
SAMPLES = "/brokerage/samples"


def _hide(client, nxt=BOOK):
    return client.post(SAMPLES, data={"hide": "1", "next": nxt}, follow_redirects=False)


def _show(client, nxt=BOOK):
    return client.post(SAMPLES, data={"hide": "0", "next": nxt}, follow_redirects=False)


def _mark_sample(row):
    row.is_sample = True
    db.session.commit()
    return row


def test_signed_in_pages_show_the_samples_switch(client, brk):
    brk.login(client, brk.member("buyer"))
    html = client.get(HOME).data.decode()
    assert 'action="/brokerage/samples"' in html
    assert 'aria-label="Hide sample data"' in html
    assert "Sample data is hidden" not in html
    me = client.get(ME).data.decode()
    assert "Hide sample data" in me and "data-sample-switch" in me


def test_signed_out_pages_have_no_samples_switch(client):
    html = client.get("/brokerage/login").data.decode()
    assert "/brokerage/samples" not in html


def test_hide_samples_clears_the_book_market_and_home(client, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    real = brk.listing(seller, ref="D-REAL1")
    sample = brk.listing(seller, ref="D-SAMP1", is_sample=True)
    db.session.add(MarketRef(workspace_id=seller.workspace_id, name="Sample hub", energy_type="power",
                             value=40.0, unit="$/MWh", as_of="2026-12-01", source="Sample",
                             is_sample=True, sort_order=1))
    db.session.commit()
    brk.login(client, buyer)

    shown = client.get(BOOK).data.decode()
    assert real.ref in shown and sample.ref in shown
    assert "Sample hub" in client.get(HOME).data.decode()

    hidden = _hide(client)
    assert hidden.status_code == 302
    assert "cp_hide_samples=1" in hidden.headers.get("Set-Cookie", "")

    book = client.get(BOOK).data.decode()
    assert real.ref in book and sample.ref not in book
    assert ">Sample<" not in book
    assert client.get(f"/brokerage/deals/{sample.ref}").status_code == 404
    assert client.get(f"/brokerage/deals/{real.ref}").status_code == 200

    home = client.get(HOME).data.decode()
    assert sample.ref not in home and real.ref in home
    assert "Sample hub" not in home
    assert "Sample data is hidden" in home
    assert 'aria-label="Show sample data"' in home

    market = client.get(MARKET).data.decode()
    assert "Sample deals are hidden" in market
    assert "Sample hub" not in market
    assert 'data-kpi="active"' in market


def test_show_samples_brings_the_rows_back(client, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    sample = brk.listing(seller, ref="D-SAMP2", is_sample=True)
    brk.login(client, buyer)
    _hide(client)
    assert sample.ref not in client.get(BOOK).data.decode()
    shown = _show(client)
    assert shown.status_code == 302
    assert sample.ref in client.get(BOOK).data.decode()
    assert client.get(f"/brokerage/deals/{sample.ref}").status_code == 200
    assert db.session.execute(db.select(Listing).filter_by(ref=sample.ref)).scalar() is not None


def test_hide_samples_clears_contacts_messages_and_desk(client, brk):
    broker = brk.member("broker", name="Real Broker")
    sample_person = _mark_sample(brk.member("buyer", name="Sample Buyer West"))
    real_person = brk.member("buyer", name="Real Buyer West")
    db.session.add(Contact(workspace_id=broker.workspace_id, owner_id=broker.id, name="Sample Contact",
                           phone_e164=sample_person.phone_e164, is_sample=True))
    db.session.add(Contact(workspace_id=broker.workspace_id, owner_id=broker.id, name="Real Contact",
                           phone_e164=real_person.phone_e164, is_sample=False))
    db.session.commit()
    seller = _mark_sample(brk.member("seller", name="Sample Seller"))
    sample_listing = brk.listing(seller, ref="D-SAMP3", is_sample=True)
    room = brk.room(sample_listing, sample_person)
    thread = queries.thread_between(broker, sample_person, create=True)
    db.session.commit()
    db.session.add(ThreadMessage(workspace_id=broker.workspace_id, thread_id=thread.id,
                                 sender_id=sample_person.id, body="Sample hello", created_at=utcnow()))
    thread.last_message_at = utcnow()
    db.session.commit()
    sample_contact_id = db.session.execute(
        db.select(Contact.id).filter_by(owner_id=broker.id, name="Sample Contact")).scalar()

    manager = brk.manager()
    brk.login(client, broker)
    _hide(client, "/brokerage/contacts")
    contacts = client.get("/brokerage/contacts").data.decode()
    assert "Real Contact" in contacts and "Sample Contact" not in contacts
    assert client.get(f"/brokerage/contacts/{sample_contact_id}/edit").status_code == 404

    messages = client.get("/brokerage/messages").data.decode()
    assert "Sample Buyer West" not in messages
    assert client.get(f"/brokerage/t/{thread.id}").status_code == 404
    assert client.get(f"/brokerage/rooms/{room.id}").status_code == 404

    brk.logout(client)
    brk.login(client, manager)
    _hide(client, "/brokerage/manager")
    desk = client.get("/brokerage/manager").data.decode()
    assert "Sample Buyer West" not in desk and "Sample Seller" not in desk
    members = client.get("/brokerage/manager/members").data.decode()
    assert "Real Broker" in members and "Sample Buyer West" not in members
    assert client.get(f"/brokerage/manager/members/{sample_person.id}").status_code == 404
    assert db.session.get(Member, sample_person.id).is_sample is True


def test_samples_toggle_ignores_an_outside_next_path(client, brk):
    brk.login(client, brk.member("buyer"))
    r = client.post(SAMPLES, data={"hide": "1", "next": "https://evil.example/"}, follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/brokerage/")


def test_samples_toggle_needs_a_member(client):
    r = client.post(SAMPLES, data={"hide": "1", "next": BOOK}, follow_redirects=False)
    assert r.status_code == 302
    assert "/login" in r.headers["Location"]
