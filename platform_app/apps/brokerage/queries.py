"""Read helpers shared by several pages. Each one filters on the brokerage workspace and on
what the member may see; pages should not write their own visibility rules."""
from __future__ import annotations

from sqlalchemy import or_

from platform_app.apps.brokerage import access
from platform_app.apps.brokerage.models.listing import Listing
from platform_app.apps.brokerage.models.room import Message, Room, RoomRead
from platform_app.core.extensions import db


# --- listings ------------------------------------------------------------------------------
def listing_by_ref_or_404(ref: str) -> Listing:
    from flask import abort
    listing = db.session.execute(access.scoped(Listing).filter_by(ref=(ref or "").upper())).scalar()
    if listing is None:
        abort(404)
    return listing


def can_view_listing(member, listing) -> bool:
    """Active listings are visible to every member; other statuses only to the owner, the
    parties of one of its rooms and managers."""
    if listing is None or member is None:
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
    return member is not None and room is not None and (member.id in room.party_ids() or member.is_manager)


def room_or_404(room_id, member) -> Room:
    """The room if `member` may read it, else 404 (no existence leak)."""
    from flask import abort
    room = db.session.get(Room, room_id)
    if room is None or room.workspace_id != access.workspace_id() or not can_view_room(member, room):
        abort(404)
    return room


def rooms_for(member):
    """select(Room) for the rooms `member` is a party of, newest activity first."""
    return (access.scoped(Room)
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
