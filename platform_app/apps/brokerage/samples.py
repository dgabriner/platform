"""Hide Counterparty sample rows for one browser.

The switch lives in the `cp_hide_samples` cookie (`1` hides). Sample rows stay in the
database. CLI seed and clear-samples ignore the cookie, because they run with no request.
"""
from __future__ import annotations

from flask import abort, has_request_context, request, url_for
from sqlalchemy import or_

from platform_app.apps.brokerage import access
from platform_app.apps.brokerage.models.contact import Contact
from platform_app.apps.brokerage.models.listing import Listing
from platform_app.apps.brokerage.models.market import MarketRef
from platform_app.apps.brokerage.models.member import Member
from platform_app.apps.brokerage.models.room import Room
from platform_app.apps.brokerage.models.thread import Thread
from platform_app.core.extensions import db

COOKIE = "cp_hide_samples"
COOKIE_MAX_AGE = 365 * 24 * 3600


def hidden() -> bool:
    """True when this browser asked to hide sample rows."""
    return has_request_context() and request.cookies.get(COOKIE) == "1"


def hides_listing(listing) -> bool:
    return hidden() and listing is not None and bool(listing.is_sample)


def hides_member(member) -> bool:
    return hidden() and member is not None and bool(member.is_sample)


def hides_contact(contact) -> bool:
    return hidden() and contact is not None and bool(contact.is_sample)


def hides_room(room) -> bool:
    if not hidden() or room is None:
        return False
    if room.listing is not None and room.listing.is_sample:
        return True
    for party in (room.buyer, room.seller, room.broker):
        if party is not None and party.is_sample:
            return True
    return False


def reject_member(member) -> None:
    if hides_member(member):
        abort(404)


def reject_contact(contact) -> None:
    if hides_contact(contact):
        abort(404)


def listing_clause():
    return Listing.is_sample.is_(False) if hidden() else None


def member_clause():
    return Member.is_sample.is_(False) if hidden() else None


def contact_clause():
    return Contact.is_sample.is_(False) if hidden() else None


def ref_clause():
    return MarketRef.is_sample.is_(False) if hidden() else None


def apply_listing(stmt):
    clause = listing_clause()
    return stmt.where(clause) if clause is not None else stmt


def apply_member(stmt):
    clause = member_clause()
    return stmt.where(clause) if clause is not None else stmt


def apply_contact(stmt):
    clause = contact_clause()
    return stmt.where(clause) if clause is not None else stmt


def apply_ref_where(ws_id):
    conds = [MarketRef.workspace_id == ws_id]
    clause = ref_clause()
    if clause is not None:
        conds.append(clause)
    return conds


def listing_where(ws_id):
    conds = [Listing.workspace_id == ws_id]
    clause = listing_clause()
    if clause is not None:
        conds.append(clause)
    return conds


def room_where(ws_id):
    conds = [Room.workspace_id == ws_id]
    if hidden():
        sample_listings = db.select(Listing.id).where(
            Listing.workspace_id == ws_id, Listing.is_sample.is_(True))
        sample_members = db.select(Member.id).where(
            Member.workspace_id == ws_id, Member.is_sample.is_(True))
        conds.extend((
            Room.listing_id.notin_(sample_listings),
            Room.buyer_id.notin_(sample_members),
            Room.seller_id.notin_(sample_members),
            or_(Room.broker_id.is_(None), Room.broker_id.notin_(sample_members)),
        ))
    return conds


def apply_rooms(stmt):
    if not hidden():
        return stmt
    ws_id = access.workspace_id()
    return stmt.where(*room_where(ws_id)[1:])


def apply_threads(stmt, member):
    if not hidden() or member is None:
        return stmt
    sample_members = db.select(Member.id).where(
        Member.workspace_id == member.workspace_id, Member.is_sample.is_(True))
    return stmt.where(Thread.member_a_id.notin_(sample_members), Thread.member_b_id.notin_(sample_members))


def drop_sample_ids(ids: set[int], workspace_id: int) -> set[int]:
    if not hidden() or not ids:
        return ids
    sample = set(db.session.execute(
        db.select(Member.id).where(Member.workspace_id == workspace_id, Member.id.in_(ids),
                                   Member.is_sample.is_(True))).scalars())
    return ids - sample


def safe_next(value) -> str:
    """A same-site Counterparty path, else the Counterparty home."""
    home = url_for("brokerage.home")
    value = (value or "").strip().rstrip("?")
    if (value.startswith("/brokerage") and len(value) <= 200 and value.isprintable()
            and "//" not in value and "\\" not in value):
        return value
    if value in ("/", home):
        return home
    return home
