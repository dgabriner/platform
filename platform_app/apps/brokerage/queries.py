"""Read helpers shared by several pages. Each one filters on the brokerage workspace and on
what the member may see; pages should not write their own visibility rules."""
from __future__ import annotations

from sqlalchemy import or_

from platform_app.apps.brokerage import access, samples
from platform_app.apps.brokerage.models.listing import Listing
from platform_app.apps.brokerage.models.room import Message, Room, RoomRead
from platform_app.core.extensions import db


# --- listings ------------------------------------------------------------------------------
def listing_by_ref_or_404(ref: str) -> Listing:
    from flask import abort
    listing = db.session.execute(access.scoped(Listing).filter_by(ref=(ref or "").upper())).scalar()
    if listing is None or samples.hides_listing(listing):
        abort(404)
    return listing


def can_view_listing(member, listing) -> bool:
    """Active listings are visible to every member; other statuses only to the owner, the
    parties of one of its rooms and managers."""
    if listing is None or member is None or samples.hides_listing(listing):
        return False
    if listing.status == "active" or member.is_manager or listing.owner_id == member.id:
        return True
    return db.session.execute(
        db.select(Room.id).where(Room.workspace_id == listing.workspace_id, Room.listing_id == listing.id, or_(
            Room.buyer_id == member.id, Room.seller_id == member.id, Room.broker_id == member.id))
    ).first() is not None


def can_edit_listing(member, listing) -> bool:
    return member is not None and listing is not None and (listing.owner_id == member.id or member.is_manager)


# --- rooms ---------------------------------------------------------------------------------
def can_view_room(member, room) -> bool:
    return (member is not None and room is not None and not samples.hides_room(room)
            and (member.id in room.party_ids() or member.is_manager))


def room_or_404(room_id, member) -> Room:
    """The room if `member` may read it, else 404 (no existence leak)."""
    from flask import abort
    if not access.valid_id(room_id):
        abort(404)
    room = db.session.get(Room, room_id)
    if room is None or room.workspace_id != access.workspace_id() or not can_view_room(member, room):
        abort(404)
    return room


def rooms_for(member):
    """select(Room) for the rooms `member` is a party of, newest activity first."""
    return samples.apply_rooms(
        access.scoped(Room)
        .where(or_(Room.buyer_id == member.id, Room.seller_id == member.id, Room.broker_id == member.id))
        .order_by(db.func.coalesce(Room.last_message_at, Room.created_at).desc(), Room.id.desc()))


def unread_room_ids(member) -> set[int]:
    """Rooms of `member` with a message from someone else after the member last opened them."""
    if member is None:
        return set()
    read_at = (db.select(RoomRead.last_read_at)
               .where(RoomRead.room_id == Room.id, RoomRead.member_id == member.id)
               .correlate(Room).scalar_subquery())
    newer = (db.select(Message.id)
             .where(Message.room_id == Room.id,
                    or_(Message.sender_id.is_(None), Message.sender_id != member.id),
                    or_(read_at.is_(None), Message.created_at > read_at))
             .correlate(Room).exists())
    stmt = rooms_for(member).with_only_columns(Room.id).where(newer).order_by(None)
    return set(db.session.execute(stmt).scalars().all())


def unread_room_count(member) -> int:
    return len(unread_room_ids(member))


def mark_room_read(room, member) -> None:
    from platform_app.core.utils import utcnow
    row = db.session.execute(db.select(RoomRead).filter_by(room_id=room.id, member_id=member.id)).scalar()
    if row is None:
        db.session.add(RoomRead(workspace_id=room.workspace_id, room_id=room.id, member_id=member.id,
                                last_read_at=utcnow()))
    else:
        row.last_read_at = utcnow()


def label_for(room, member, viewer) -> str:
    """How `viewer` sees `member` in `room`: real name after the reveal (or for managers, or for
    a broker, who is named from the start), else the anonymous label (Buyer K7F2)."""
    if member is None:
        return "Brokerage"
    side = room.side_of(member)
    if viewer is not None and viewer.id == member.id:
        return "You"
    if viewer is not None and viewer.is_manager:
        return f"{member.display_name} ({member.public_label})"
    if side == "broker" or (room.revealed and viewer is not None and viewer.id in room.party_ids()):
        return member.display_name
    role = {"buyer": "Buyer", "seller": "Seller", "broker": "Broker"}.get(side, member.role_label)
    return f"{role} {member.handle}"


# --- direct texts --------------------------------------------------------------------------
def known_member_ids(member) -> set[int]:
    """Active members `member` may text: people who already know each other.

    In my contacts (by phone) or I am in theirs; one invited the other; one shared a deal with the
    other; we are parties of the same deal room where names are shown (revealed, or one of us is the
    room's broker, who is named from the start); we already have a thread; managers (everyone may
    text a manager and a manager may text everyone)."""
    from platform_app.apps.brokerage.models.contact import Contact
    from platform_app.apps.brokerage.models.listing import Share
    from platform_app.apps.brokerage.models.member import Member
    from platform_app.apps.brokerage.models.thread import Thread
    if member is None:
        return set()
    ws = member.workspace_id
    q = []
    my_phones = db.select(Contact.phone_e164).where(Contact.workspace_id == ws, Contact.owner_id == member.id)
    q.append(db.select(Member.id).where(Member.workspace_id == ws, Member.phone_e164.in_(my_phones)))
    q.append(db.select(Contact.owner_id).where(Contact.workspace_id == ws, Contact.phone_e164 == member.phone_e164))
    q.append(db.select(Member.id).where(Member.workspace_id == ws, Member.invited_by_id == member.id))
    q.append(db.select(Share.from_id).where(Share.workspace_id == ws, Share.to_member_id == member.id))
    q.append(db.select(Share.to_member_id).where(Share.workspace_id == ws, Share.from_id == member.id,
                                                 Share.to_member_id.is_not(None)))
    # Only threads with at least one text count: opening an empty chat (a GET) makes nobody known.
    q.append(db.select(Thread.member_a_id).where(Thread.workspace_id == ws, Thread.member_b_id == member.id,
                                                 Thread.last_message_at.is_not(None)))
    q.append(db.select(Thread.member_b_id).where(Thread.workspace_id == ws, Thread.member_a_id == member.id,
                                                 Thread.last_message_at.is_not(None)))
    q.append(db.select(Member.id).where(Member.workspace_id == ws, Member.is_manager.is_(True)))
    if member.is_manager:
        q.append(db.select(Member.id).where(Member.workspace_id == ws))
    ids: set[int] = set()
    for stmt in q:
        ids.update(i for i in db.session.execute(stmt).scalars().all() if i is not None)
    if member.invited_by_id:
        ids.add(member.invited_by_id)
    mine = db.session.execute(
        db.select(Room).where(Room.workspace_id == ws, or_(
            Room.buyer_id == member.id, Room.seller_id == member.id, Room.broker_id == member.id))).scalars().all()
    for room in mine:
        if room.revealed:
            ids.update(room.party_ids())
        elif room.broker_id is not None and member.id != room.broker_id:
            ids.add(room.broker_id)  # the broker is named to both sides from the start; the broker
            # does not learn the seller (or anyone else) before the reveal
    ids.discard(member.id)
    if not ids:
        return set()
    active = db.session.execute(
        db.select(Member.id).where(Member.workspace_id == ws, Member.id.in_(ids), Member.status == "active")
    ).scalars().all()
    return samples.drop_sample_ids(set(active), ws)


def details_member_ids(member) -> set[int]:
    """Members whose company and phone `member` may see in texting: people who are in my contacts or
    have me in theirs, people one of us invited, and parties of a revealed deal room with me.
    Managers see everyone's. Everyone else in Messages shows a name only."""
    from platform_app.apps.brokerage.models.contact import Contact
    from platform_app.apps.brokerage.models.member import Member
    if member is None:
        return set()
    ws = member.workspace_id
    if member.is_manager:
        ids = set(db.session.execute(db.select(Member.id).where(Member.workspace_id == ws)).scalars())
        return samples.drop_sample_ids(ids, ws)
    ids: set[int] = set()
    my_phones = db.select(Contact.phone_e164).where(Contact.workspace_id == ws, Contact.owner_id == member.id)
    for stmt in (
            db.select(Member.id).where(Member.workspace_id == ws, Member.phone_e164.in_(my_phones)),
            db.select(Contact.owner_id).where(Contact.workspace_id == ws, Contact.phone_e164 == member.phone_e164),
            db.select(Member.id).where(Member.workspace_id == ws, Member.invited_by_id == member.id)):
        ids.update(db.session.execute(stmt).scalars().all())
    if member.invited_by_id:
        ids.add(member.invited_by_id)
    for room in db.session.execute(db.select(Room).where(Room.workspace_id == ws, or_(
            Room.buyer_id == member.id, Room.seller_id == member.id, Room.broker_id == member.id))).scalars():
        if room.revealed:
            ids.update(room.party_ids())
    ids.discard(member.id)
    return samples.drop_sample_ids(ids, ws)


def may_see_details(member, other) -> bool:
    return member is not None and other is not None and other.id in details_member_ids(member)


def can_text(member, other) -> bool:
    return (member is not None and other is not None and member.id != other.id and member.is_active_member
            and other.workspace_id == member.workspace_id and other.id in known_member_ids(member))


def thread_between(member, other, create: bool = False):
    """The pair's thread, or None; with create=True, a new one (caller checks can_text and commits)."""
    from platform_app.apps.brokerage.models.thread import Thread
    a, b = Thread.ordered(member.id, other.id)
    thread = db.session.execute(
        db.select(Thread).filter_by(workspace_id=member.workspace_id, member_a_id=a, member_b_id=b)).scalar()
    if thread is None and create:
        thread = Thread(workspace_id=member.workspace_id, member_a_id=a, member_b_id=b, created_by_id=member.id)
        db.session.add(thread)
        db.session.flush()
    return thread


def thread_or_404(thread_id, member):
    from flask import abort

    from platform_app.apps.brokerage.models.thread import Thread
    if not access.valid_id(thread_id):
        abort(404)
    thread = db.session.get(Thread, thread_id)
    if thread is None or thread.workspace_id != access.workspace_id() or not thread.has(member):
        abort(404)
    other = thread.other(member)
    if samples.hides_member(other):
        abort(404)
    return thread


def threads_for(member):
    from platform_app.apps.brokerage.models.thread import Thread
    return samples.apply_threads(
        access.scoped(Thread)
        .where(or_(Thread.member_a_id == member.id, Thread.member_b_id == member.id))
        .order_by(db.func.coalesce(Thread.last_message_at, Thread.created_at).desc(), Thread.id.desc()),
        member)


def unread_thread_ids(member) -> set[int]:
    from sqlalchemy import and_, case

    from platform_app.apps.brokerage.models.thread import Thread, ThreadMessage
    if member is None:
        return set()
    my_read = case((Thread.member_a_id == member.id, Thread.a_read_at), else_=Thread.b_read_at)
    newer = (db.select(ThreadMessage.id)
             .where(ThreadMessage.thread_id == Thread.id, ThreadMessage.sender_id != member.id,
                    or_(my_read.is_(None), ThreadMessage.created_at > my_read))
             .correlate(Thread).exists())
    stmt = samples.apply_threads(
        db.select(Thread.id)
        .where(Thread.workspace_id == member.workspace_id,
               or_(Thread.member_a_id == member.id, Thread.member_b_id == member.id), and_(newer)),
        member)
    return set(db.session.execute(stmt).scalars().all())


def unread_total(member) -> int:
    """Badge on the Messages tab: deal rooms plus direct threads with something new."""
    return unread_room_count(member) + len(unread_thread_ids(member))
