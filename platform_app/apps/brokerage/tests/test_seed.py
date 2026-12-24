"""The sample market seed (market_seed.py) and its commands: seed-market, --refresh-refs, clear-samples."""
import datetime as dt
import re
from pathlib import Path

import pytest

from platform_app.apps.brokerage import access, queries, seed_data, services
from platform_app.apps.brokerage import market_seed as seed
from platform_app.apps.brokerage.models.contact import Contact
from platform_app.apps.brokerage.models.listing import Listing, Share
from platform_app.apps.brokerage.models.market import MarketRef
from platform_app.apps.brokerage.models.member import Member
from platform_app.apps.brokerage.models.room import Message, Room
from platform_app.apps.brokerage.models.thread import Thread, ThreadMessage
from platform_app.core.extensions import db
from platform_app.core.models import User
from platform_app.core.models.workspace import Membership
from platform_app.core.utils import utcnow

SAMPLE_AREAS = ("303", "404", "503", "602", "703")
DASHES = ("\u2013", "\u2014")


@pytest.fixture(autouse=True)
def _fast_hash(app):
    app.config["PASSWORD_HASH_METHOD"] = "pbkdf2:sha256:1"


def _run(app, *args, input=None):
    return app.test_cli_runner().invoke(args=["brokerage", *args], input=input)


def _count(model, *where):
    return db.session.execute(db.select(db.func.count()).select_from(model).where(*where)).scalar()


def _samples():
    return db.session.execute(db.select(Member).where(Member.is_sample.is_(True)).order_by(Member.id)).scalars().all()


def _all_seed_text():
    """Every piece of text the seed writes, for the dash and contact-detail checks."""
    rows = [m.display_name for m in _samples()] + [m.company or "" for m in _samples()]
    rows += [b for b, in db.session.execute(db.select(Message.body))]
    rows += [b for b, in db.session.execute(db.select(ThreadMessage.body))]
    rows += [f"{c.name} {c.company or ''} {c.notes or ''}" for c in db.session.execute(db.select(Contact)).scalars()]
    rows += [s.note or "" for s in db.session.execute(db.select(Share)).scalars()]
    return rows


# --- seed-market ------------------------------------------------------------------------------------
def test_seed_market_needs_yes(app):
    result = _run(app, "seed-market", input="\n")
    assert result.exit_code != 0 and "--yes" in result.output
    assert _count(MarketRef) == 0 and _count(Member) == 0


def test_seed_market_creates_the_sample_market(app):
    result = _run(app, "seed-market", "--yes", input="\n")
    assert result.exit_code == 0, result.output
    assert "Primary broker mobile (blank to skip)" in result.output and "Added " in result.output

    assert _count(MarketRef, MarketRef.is_sample.is_(True)) == len(seed_data.INDICATORS)
    rggi = db.session.execute(db.select(MarketRef).filter_by(name=seed_data.INDICATORS[0]["name"])).scalar()
    first = seed_data.INDICATORS[0]
    assert (rggi.value, rggi.source, rggi.url, rggi.as_of, rggi.confidence, rggi.sort_order) == (
        first["value"], first["source"], first["url"], first["as_of"], first["confidence"], first["sort_order"])

    members = _samples()
    assert len(members) == 10 and all(m.status == "active" for m in members)
    roles = [m.role for m in members]
    assert (roles.count("seller"), roles.count("buyer"), roles.count("broker")) == (6, 3, 1)
    for m in members:
        assert "Sample" in m.display_name and "Sample" in (m.company or "")
        assert re.fullmatch(r"\+1(303|404|503|602|703)55501\d\d", m.phone_e164), m.phone_e164
        assert not m.is_manager and m.user.email.endswith("@phone.brokerage.invalid")
        assert not access.check_pin(m, "2468")  # random PINs nobody is told

    listings = db.session.execute(db.select(Listing).order_by(Listing.id)).scalars().all()
    assert len(listings) == len(seed_data.LISTINGS) and all(listing.is_sample for listing in listings)
    sample_ids = {m.id for m in members}
    assert all(listing.owner_id in sample_ids for listing in listings)
    broker = next(m for m in members if m.role == "broker")
    assert sum(1 for listing in listings if listing.owner_id == broker.id) == 2
    now = utcnow()
    assert all(now - dt.timedelta(days=31) < listing.created_at < now for listing in listings)
    assert sum(1 for listing in listings if listing.created_at > now - dt.timedelta(days=7)) >= 5
    assert all(dt.date(2027, 1, 1) <= listing.start_date <= dt.date(2028, 12, 1) for listing in listings)
    for listing in listings:
        if listing.quantity_unit in ("MWh", "REC", "tCO2e", "MMBtu") and listing.price is not None:
            assert listing.total_value == pytest.approx(listing.quantity * listing.price)
        else:
            assert listing.total_value is None

    rooms = db.session.execute(db.select(Room)).scalars().all()
    assert len(rooms) == 8 and all(r.broker_id is None for r in rooms)
    assert {r.stage for r in rooms} == {"inquiry", "negotiating", "revealed", "contract", "closed", "declined"}
    for room in rooms:
        assert room.buyer.is_sample and room.seller.is_sample and room.buyer.role == "buyer"
        msgs = room.messages
        assert 3 <= len(msgs) <= 8 and msgs[0].kind == "system" and "is interested in" in msgs[0].body
        assert room.last_message_at == max(m.created_at for m in msgs) < now
        assert room.listing.created_at < room.created_at == msgs[0].created_at  # posted before anyone asks
        assert any(m.kind == "text" for m in msgs)
        if room.stage == "contract":
            assert room.listing.status == "under_contract" and room.revealed
        elif room.stage == "closed":
            assert room.listing.status == "closed" and room.revealed
        elif room.stage == "revealed":
            assert room.revealed and room.listing.status == "active"
        else:
            assert not room.revealed and room.listing.status == "active"
    for text in _all_seed_text():
        assert not any(d in text for d in DASHES), text
    assert _count(Contact) == 0 and _count(Thread) == 0  # no broker given


def test_seed_market_is_idempotent(app):
    assert _run(app, "seed-market", "--yes", input="\n").exit_code == 0
    before = [_count(m) for m in (MarketRef, Member, User, Listing, Room, Message)]
    again = _run(app, "seed-market", "--yes", "--broker-phone", "")
    assert again.exit_code == 0 and "already loaded; nothing added" in again.output
    assert [_count(m) for m in (MarketRef, Member, User, Listing, Room, Message)] == before


def test_refresh_refs_reloads_only_reference_prices(app):
    result = _run(app, "seed-market", "--yes", "--refresh-refs")
    assert result.exit_code == 0 and f"0 removed, {len(seed_data.INDICATORS)} added" in result.output
    assert _count(Member) == 0 and _count(Listing) == 0  # nothing else, and no prompt
    ref = db.session.execute(db.select(MarketRef).order_by(MarketRef.id)).scalars().first()
    ref.value = 1.0
    db.session.delete(db.session.execute(db.select(MarketRef).order_by(MarketRef.id.desc())).scalars().first())
    db.session.commit()
    result = _run(app, "seed-market", "--yes", "--refresh-refs")
    assert f"{len(seed_data.INDICATORS) - 1} removed, {len(seed_data.INDICATORS)} added" in result.output
    assert _count(MarketRef) == len(seed_data.INDICATORS)
    assert db.session.execute(db.select(MarketRef.value).filter_by(name=seed_data.INDICATORS[0]["name"])).scalar() \
        == seed_data.INDICATORS[0]["value"]


# --- the primary broker -----------------------------------------------------------------------------
def test_broker_part_from_the_option(app, brk):
    broker = brk.member("broker", name="Real Broker", company="Real Desk")
    result = _run(app, "seed-market", "--yes", "--broker-phone", access.format_phone(broker.phone_e164))
    assert result.exit_code == 0, result.output
    assert broker.display_name not in result.output and broker.phone_e164 not in result.output

    contacts = db.session.execute(db.select(Contact).filter_by(owner_id=broker.id)).scalars().all()
    assert len(contacts) == 12 and all(c.is_sample for c in contacts)
    sample_phones = {m.phone_e164: m for m in _samples()}
    linked = [c for c in contacts if c.phone_e164 in sample_phones]
    assert len(linked) == 5
    assert all(re.fullmatch(r"\+1(303|404|503|602|703)55501\d\d", c.phone_e164) for c in contacts)

    shares = db.session.execute(db.select(Share).filter_by(from_id=broker.id)).scalars().all()
    assert len(shares) == 2 and len({s.to_member_id for s in shares}) == 2
    assert all(s.to_member.is_sample and s.to_member.role == "buyer" and s.listing.is_sample for s in shares)

    rooms = db.session.execute(db.select(Room).filter_by(broker_id=broker.id)).scalars().all()
    assert len(rooms) == 2 and all(r.buyer.is_sample and r.buyer.role == "buyer" for r in rooms)
    assert {r.listing_id for r in rooms} == {s.listing_id for s in shares}
    assert all(any(m.sender_id == broker.id for m in r.messages) for r in rooms)
    assert len(queries.unread_room_ids(broker)) == 1

    threads = db.session.execute(queries.threads_for(broker)).scalars().all()
    assert len(threads) == 4
    for t in threads:
        other = t.other(broker)
        assert other.is_sample and queries.can_text(broker, other) and queries.can_text(other, broker)
        assert 8 <= len(t.messages) <= 15
        assert {m.sender_id for m in t.messages} == {broker.id, other.id}
        assert t.last_message_at == t.messages[-1].created_at < utcnow()
    assert len(queries.unread_thread_ids(broker)) == 2
    for text in _all_seed_text():
        assert broker.display_name not in text and "Real Desk" not in text
        assert broker.phone_e164 not in text and broker.phone_e164[2:] not in text
        assert not any(d in text for d in DASHES), text

    counts = [_count(m) for m in (Contact, Share, Room, Thread, ThreadMessage, Message)]
    again = _run(app, "seed-market", "--yes", "--broker-phone", broker.phone_e164)
    assert again.exit_code == 0 and "nothing added" in again.output
    assert [_count(m) for m in (Contact, Share, Room, Thread, ThreadMessage, Message)] == counts


def test_broker_part_from_the_prompt(app, brk):
    broker = brk.manager(name="Prompted Broker")
    result = _run(app, "seed-market", "--yes", input=f"{broker.phone_e164}\n")
    assert result.exit_code == 0, result.output
    assert _count(Contact, Contact.owner_id == broker.id) == 12
    assert len(queries.unread_thread_ids(broker)) == 2


def test_broker_added_on_a_second_run(app, brk):
    broker = brk.member("broker")
    assert _run(app, "seed-market", "--yes", input="\n").exit_code == 0
    result = _run(app, "seed-market", "--yes", "--broker-phone", broker.phone_e164)
    assert result.exit_code == 0 and "12 contacts" in result.output and "4 threads" in result.output
    assert _count(Member, Member.is_sample.is_(True)) == 10 and _count(Listing) == len(seed_data.LISTINGS)


@pytest.mark.parametrize("case", ["unknown", "disabled", "invalid", "sample"])
def test_bad_broker_phone_is_refused_before_anything_is_added(app, brk, case):
    if case == "sample":
        assert _run(app, "seed-market", "--yes", input="\n").exit_code == 0
        phone = seed.MEMBERS[0][4]
    elif case == "disabled":
        phone = brk.member("broker", status="disabled").phone_e164
    elif case == "unknown":
        brk.member("seller")
        phone = brk.phone()
    else:
        phone = "call me"
    before = [_count(m) for m in (MarketRef, Member, Listing, Room, Contact, Thread)]
    result = _run(app, "seed-market", "--yes", "--broker-phone", phone)
    assert result.exit_code != 0 and "Error" in result.output and "Traceback" not in result.output
    db.session.rollback()
    assert [_count(m) for m in (MarketRef, Member, Listing, Room, Contact, Thread)] == before


# --- anonymity of seeded text -------------------------------------------------------------------------
def test_seeded_text_shown_before_a_reveal_has_no_contact_details(app, brk):
    broker = brk.member("broker", name="Real Broker")
    seed.seed_market(broker_phone=broker.phone_e164)
    db.session.commit()
    people = _samples() + [broker]
    for listing in db.session.execute(db.select(Listing)).scalars():
        for text in (listing.details, listing.delivery_point):
            assert access.contact_info_in(text) is None, text
    for share in db.session.execute(db.select(Share)).scalars():
        assert access.contact_info_in(share.note) is None
    pre_reveal = 0
    for room in db.session.execute(db.select(Room)).scalars():
        both_at = max(room.buyer_reveal_at, room.seller_reveal_at) if room.revealed else None
        for msg in room.messages:
            if both_at is not None and msg.created_at > both_at:
                continue
            pre_reveal += 1
            assert access.contact_info_in(msg.body) is None, msg.body
            for p in people:
                assert p.display_name not in msg.body and (p.company or "\0") not in msg.body, msg.body
    assert pre_reveal > 30
    for msg in db.session.execute(db.select(ThreadMessage)).scalars():
        assert access.contact_info_in(msg.body) is None, msg.body


def test_flask_seed_hook_still_callable():
    import platform_app.apps.brokerage as pkg
    assert callable(pkg.seed) and seed.seed_market  # market_seed must not shadow the package's seed()


def test_seed_module_has_no_dashes_or_real_looking_phones():
    source = Path(seed.__file__).read_text(encoding="utf-8")
    assert not any(d in source for d in DASHES)
    for phone in re.findall(r'"\+1(\d{10})"', source):
        assert phone[:3] in SAMPLE_AREAS and phone[3:8] == "55501", phone


# --- clear-samples ------------------------------------------------------------------------------------
def test_clear_samples_needs_yes(app):
    seed.seed_market()
    db.session.commit()
    result = _run(app, "clear-samples")
    assert result.exit_code != 0 and _count(Member) == 10


def test_clear_samples_removes_samples_and_keeps_real_rows(app, brk):
    from platform_app.core.models.alert import Notification

    brk.phone()  # skip +12025550100: sample-deals uses that number for its sample seller
    seller = brk.member("seller", name="Real Seller")
    buyer = brk.member("buyer", name="Real Buyer")
    broker = brk.member("broker", name="Real Broker")
    real_listing = brk.listing(seller)
    real_room = brk.room(real_listing, buyer, broker=broker)
    brk.message(real_room, buyer, "Is the price firm?")
    real_contact = Contact(workspace_id=broker.workspace_id, owner_id=broker.id, name="Real Buyer",
                           phone_e164=buyer.phone_e164)
    db.session.add(real_contact)
    db.session.commit()
    real_thread = queries.thread_between(broker, buyer, create=True)
    db.session.add(ThreadMessage(workspace_id=broker.workspace_id, thread_id=real_thread.id, sender_id=broker.id,
                                 body="Call you at noon about the ERCOT block."))
    db.session.add(Share(workspace_id=broker.workspace_id, listing_id=real_listing.id, from_id=broker.id,
                         to_member_id=buyer.id))
    db.session.commit()

    assert _run(app, "seed-market", "--yes", "--broker-phone", broker.phone_e164).exit_code == 0
    assert _run(app, "sample-deals", "--yes").exit_code == 0  # the older sample seller and its deals
    sample_listing = db.session.execute(db.select(Listing).where(Listing.is_sample.is_(True))).scalars().first()
    # A real share of a sample deal and a share invite for one: both go with it. (A real member's
    # deal room on a sample deal is kept: see the next test. test-change, security review finding 11.)
    db.session.add(Share(workspace_id=broker.workspace_id, listing_id=sample_listing.id, from_id=broker.id,
                         to_member_id=buyer.id))
    services.create_invite(created_by=broker, listing=sample_listing, label="share")
    access.notify(_samples()[0], "New interest", "x")
    db.session.commit()
    sample_users = [m.user_id for m in _samples()]
    assert len(sample_users) == 11

    result = _run(app, "clear-samples", "--yes")
    assert result.exit_code == 0, result.output
    assert "Removed" in result.output and "11 members" in result.output
    db.session.expire_all()
    assert _count(Member, Member.is_sample.is_(True)) == 0
    assert _count(Listing, Listing.is_sample.is_(True)) == 0
    assert _count(Contact, Contact.is_sample.is_(True)) == 0
    assert _count(MarketRef) == 0
    assert _count(User, User.id.in_(sample_users)) == 0 and _count(Membership, Membership.user_id.in_(sample_users)) == 0
    assert _count(Notification, Notification.user_id.in_(sample_users)) == 0

    # Real rows survive.
    assert {m.id for m in db.session.execute(db.select(Member)).scalars()} == {seller.id, buyer.id, broker.id}
    assert [listing.id for listing in db.session.execute(db.select(Listing)).scalars()] == [real_listing.id]
    assert [r.id for r in db.session.execute(db.select(Room)).scalars()] == [real_room.id]
    assert [m.body for m in db.session.get(Room, real_room.id).messages] == ["Is the price firm?"]
    assert [c.id for c in db.session.execute(db.select(Contact)).scalars()] == [real_contact.id]
    assert [t.id for t in db.session.execute(db.select(Thread)).scalars()] == [real_thread.id]
    assert _count(ThreadMessage) == 1 and _count(Share) == 1
    assert queries.can_text(broker, buyer)

    again = _run(app, "clear-samples", "--yes")
    assert again.exit_code == 0 and "nothing removed" in again.output


def test_clear_samples_keeps_a_real_members_room_on_a_sample_deal(app, brk):
    brk.phone()
    buyer = brk.member("buyer", name="Real Buyer")
    assert _run(app, "seed-market", "--yes", input="\n").exit_code == 0
    sample_listing = db.session.execute(db.select(Listing).where(Listing.is_sample.is_(True))).scalars().first()
    room = brk.room(sample_listing, buyer)
    brk.message(room, buyer, "Interested.")
    result = _run(app, "clear-samples", "--yes")
    assert result.exit_code == 0 and "Kept 1 listings" in result.output, result.output
    db.session.expire_all()
    kept = db.session.get(Listing, sample_listing.id)
    assert kept is not None and kept.status == "withdrawn"
    assert [m.body for m in db.session.get(Room, room.id).messages] == ["Interested."]
    assert db.session.get(Member, kept.owner_id).status == "disabled"
    assert _count(Listing, Listing.is_sample.is_(True)) == 1


def test_sample_deals_seller_is_marked_sample(app):
    assert _run(app, "sample-deals", "--yes").exit_code == 0
    seller = services.find_member_by_phone("+12025550100")
    assert seller.is_sample and seller.status == "disabled"
