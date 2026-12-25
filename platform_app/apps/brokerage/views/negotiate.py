"""Structured negotiation in a deal room: put terms forward, counter, accept, withdraw.

    POST /brokerage/rooms/<id>/proposals                 buyer or seller: new terms (a counter when
                                                          earlier terms exist); supersedes open terms
    POST /brokerage/rooms/<id>/proposals/<pid>/accept    the other principal: agree to open, unexpired
                                                          terms; records "terms agreed" with who and when
    POST /brokerage/rooms/<id>/proposals/<pid>/withdraw  the author: take open terms back

Only the buyer and the seller put terms forward or accept them; a broker reads and talks in the
room; a manager reads. Every proposal is kept (nothing is edited in place) and appears in the
conversation as a structured card. Agreeing to terms records them; it does not execute, confirm
or settle a trade, and it does not reveal anyone: names stay hidden until both sides agree to
share them, exactly as before.
"""
from __future__ import annotations

import datetime as dt

from flask import abort, flash, redirect, request
from sqlalchemy.exc import IntegrityError

from platform_app.apps.brokerage import access, proposals, queries, samples
from platform_app.apps.brokerage.access import member_required
from platform_app.apps.brokerage.models.proposal import Proposal
from platform_app.apps.brokerage.models.room import Message
from platform_app.apps.brokerage.views import bp
from platform_app.apps.brokerage.views.rooms import (
    CLOSED_STAGES,
    _actor_name,
    _locked,
    _mark_read,
    _notify_others,
    _room_url,
    _system,
)
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

PROPOSALS_PER_HOUR = 30


def room_proposals(room) -> list[Proposal]:
    """Every proposal in `room`, oldest first."""
    return db.session.execute(
        access.scoped(Proposal).where(Proposal.room_id == room.id).order_by(Proposal.seq)).scalars().all()


def can_propose(room, member, history=None) -> bool:
    if room.side_of(member) not in proposals.PRINCIPALS or room.stage in CLOSED_STAGES:
        return False
    if room.buyer.status != "active" or room.seller.status != "active":
        return False  # terms need two active parties
    history = room_proposals(room) if history is None else history
    return not any(p.status == "accepted" for p in history)


def _form_error(room, problem):
    flash(problem, "error")
    return redirect(_room_url(room, "terms"))


@bp.post("/rooms/<int:room_id>/proposals")
@member_required
def proposal_new(room_id):
    member = access.current_member()
    room = queries.room_or_404(room_id, member)
    side = room.side_of(member)
    if side not in proposals.PRINCIPALS:
        abort(403)
    room = _locked(room)
    history = room_proposals(room)
    if not can_propose(room, member, history):
        return _form_error(room, "Terms can no longer be put forward in this room.")
    now = utcnow()
    recent = sum(1 for p in history if p.author_id == member.id and p.created_at > now - dt.timedelta(hours=1))
    if recent >= PROPOSALS_PER_HOUR:
        return _form_error(room, "That is a lot of proposals at once. Wait a while and try again.")
    values, errors = proposals.parse(request.form, room, now)
    if errors:
        flash("Check the terms: " + "; ".join(errors.values()), "error")
        return redirect(_room_url(room, "terms"))
    for p in history:
        if p.status == "open":
            p.status = "superseded"
    proposal = Proposal(
        workspace_id=room.workspace_id, room_id=room.id, author_id=member.id, seq=len(history) + 1, side=side,
        quantity=values["quantity"], quantity_unit=values["quantity_unit"], price=values["price"],
        price_type=values["price_type"], start_date=values["start_date"], term_months=values["term_months"],
        shape=values["shape"], firmness=values["firmness"], expires_at=values["expires_at"],
        conditions=values["conditions"], status="open", created_at=now)
    db.session.add(proposal)
    try:
        db.session.flush()
    except IntegrityError:
        # Two sends at the same moment (a double tap): the other one is already recorded.
        db.session.rollback()
        return _form_error(room, "Those terms crossed with terms sent at the same moment. Check the latest terms.")
    kind = "Proposal" if proposal.seq == 1 else "Counterproposal"
    name = _actor_name(room, member)
    db.session.add(Message(workspace_id=room.workspace_id, room_id=room.id, sender_id=member.id, kind="proposal",
                           body=f"{kind} {proposal.seq}", proposal_id=proposal.id, created_at=now))
    room.last_message_at = now
    if room.stage == "inquiry":
        room.stage = "negotiating"
    _notify_others(room, member, f"{kind} on {room.listing.ref}",
                   f"{name} put forward {'firm' if proposal.firmness == 'firm' else 'indicative'} terms. "
                   "Open the deal room to review them.")
    _mark_read(room, member)
    db.session.commit()
    flash(f"{kind} {proposal.seq} sent. The other side can accept it, counter or reply.", "success")
    return redirect(_room_url(room, "terms"))


def _proposal_or_404(room, proposal_id) -> Proposal:
    if not access.valid_id(proposal_id):
        abort(404)
    proposal = db.session.execute(
        access.scoped(Proposal).where(Proposal.id == proposal_id, Proposal.room_id == room.id)
        .with_for_update()).scalar()
    if proposal is None:
        abort(404)
    return proposal


@bp.post("/rooms/<int:room_id>/proposals/<int:proposal_id>/accept")
@member_required
def proposal_accept(room_id, proposal_id):
    member = access.current_member()
    room = queries.room_or_404(room_id, member)
    side = room.side_of(member)
    if side not in proposals.PRINCIPALS:
        abort(403)
    room = _locked(room)
    proposal = _proposal_or_404(room, proposal_id)
    if proposal.side == side or proposal.author_id == member.id:
        abort(403)
    now = utcnow()
    if room.stage in CLOSED_STAGES:
        return _form_error(room, "This room is closed.")
    if proposal.status != "open":
        return _form_error(room, "These terms are no longer open.")
    if proposal.expired(now):
        return _form_error(room, "These terms expired. Counter with new terms, or ask for a refresh.")
    proposal.status = "accepted"
    proposal.responded_by_id = member.id
    proposal.responded_at = now
    name = _actor_name(room, member)
    text = (f"{name} accepted proposal {proposal.seq}. Terms agreed and recorded here. "
            "Confirm the deal under your own agreements.")
    _system(room, text, now)
    _notify_others(room, member, f"Terms agreed on {room.listing.ref}", text)
    _mark_read(room, member)
    db.session.commit()
    flash("Terms agreed and recorded. Next: share who you are, then confirm the deal under your own agreements.",
          "success")
    return redirect(_room_url(room, "terms"))


@bp.post("/rooms/<int:room_id>/proposals/<int:proposal_id>/withdraw")
@member_required
def proposal_withdraw(room_id, proposal_id):
    member = access.current_member()
    room = queries.room_or_404(room_id, member)
    room = _locked(room)
    proposal = _proposal_or_404(room, proposal_id)
    if proposal.author_id != member.id:
        abort(403)
    if room.stage in CLOSED_STAGES:
        return _form_error(room, "This room is closed.")
    if proposal.status != "open":
        return _form_error(room, "Only open terms can be withdrawn.")
    now = utcnow()
    proposal.status = "withdrawn"
    proposal.responded_by_id = member.id
    proposal.responded_at = now
    name = _actor_name(room, member)
    _system(room, f"{name} withdrew proposal {proposal.seq}.", now)
    _notify_others(room, member, f"Terms withdrawn on {room.listing.ref}", f"{name} withdrew proposal {proposal.seq}.")
    _mark_read(room, member)
    db.session.commit()
    flash(f"Proposal {proposal.seq} withdrawn.", "success")
    return redirect(_room_url(room, "terms"))


def cards(room, member, history=None) -> dict:
    """{proposal id: card} for every proposal in `room`, as `member` sees it. Each card compares
    the proposal with the one before it (the first with the listing's asking terms)."""
    history = room_proposals(room) if history is None else history
    now = utcnow()
    side = room.side_of(member)
    out = {}
    previous = room.listing
    for p in history:
        out[p.id] = dict(
            p=p, rows=proposals.compare(previous, p), base="Listed" if p.seq == 1 else "Was",
            expired=p.expired(now), live=p.is_live(now), kind="Proposal" if p.seq == 1 else "Counterproposal",
            author=queries.label_for(room, p.author, member),
            responder=queries.label_for(room, p.responded_by, member) if p.responded_by_id else "",
            can_accept=(p.is_live(now) and side in proposals.PRINCIPALS and side != p.side
                        and room.stage not in CLOSED_STAGES),
            can_withdraw=p.status == "open" and p.author_id == member.id and room.stage not in CLOSED_STAGES)
        previous = p
    return out


def negotiation_context(room, member) -> dict:
    """What room.html needs for the terms panel."""
    history = room_proposals(room)
    latest = history[-1] if history else None
    return dict(proposals_list=history, latest_proposal=latest,
                agreed_proposal=next((p for p in history if p.status == "accepted"), None),
                can_propose=can_propose(room, member, history), proposal_form=proposals.initial(room, latest),
                firmness_choices=proposals.FIRMNESS, firm_hours=proposals.FIRM_HOURS, price_types=proposals.PRICE_TYPES_TERMS,
                listing_rows=proposals.term_rows(room.listing))


def latest_by_room(room_ids) -> dict:
    """{room id: its newest proposal} for the inbox, in one query."""
    if not room_ids:
        return {}
    newest = (db.select(db.func.max(Proposal.id))
              .where(Proposal.workspace_id == access.workspace_id(), Proposal.room_id.in_(room_ids))
              .group_by(Proposal.room_id))
    rows = db.session.execute(db.select(Proposal).where(Proposal.id.in_(newest))).scalars().all()
    return {p.room_id: p for p in rows}


def terms_state(room, proposal, viewer) -> tuple[str, str]:
    """(words, tone) for where the terms stand, from `viewer`'s side of the room."""
    if proposal is None:
        return ("No terms yet", "muted")
    if proposal.status == "accepted":
        return ("Terms agreed", "ok")
    if proposal.status == "withdrawn":
        return ("Terms withdrawn", "muted")
    if proposal.status != "open" or proposal.expired():
        return ("Terms expired", "muted")
    side = room.side_of(viewer)
    if side == proposal.side:
        return ("Awaiting their response", "")
    if side in proposals.PRINCIPALS:
        return ("Your response", "firm")
    return ("Awaiting a response", "")


def awaiting_me(member, limit=100) -> list:
    """Rooms of `member` where the other side's open, unexpired terms wait for `member`'s answer."""
    from platform_app.apps.brokerage.models.room import Room
    if member is None:
        return []
    rooms = db.session.execute(queries.rooms_for(member).where(Room.stage.notin_(CLOSED_STAGES)).limit(limit)).scalars().all()
    latest = latest_by_room([r.id for r in rooms])
    return [r for r in rooms if terms_state(r, latest.get(r.id), member)[0] == "Your response"]


QUEUE_SHOWN = 10  # rows per Desk queue; the rest are one click away in All rooms


def desk_queues(viewer, now=None, limit=300) -> dict:
    """Workspace-wide queues for The Desk (managers): explainable, never a match or a trade.
    Each queue is sorted by urgency and cut to QUEUE_SHOWN rows; `totals` keeps the full counts.
    Rows name people by market label (Buyer K7F2), not by name: the room itself shows names to
    managers, and a work list on screen should not."""
    from sqlalchemy.orm import selectinload

    from platform_app.apps.brokerage.models.room import Room
    now = now or utcnow()
    rooms = db.session.execute(
        samples.apply_rooms(access.scoped(Room).where(Room.stage.notin_(CLOSED_STAGES)))
        .options(selectinload(Room.listing), selectinload(Room.buyer), selectinload(Room.seller),
                 selectinload(Room.broker))
        .order_by(db.func.coalesce(Room.last_message_at, Room.created_at).desc()).limit(limit)).scalars().all()
    latest = latest_by_room([r.id for r in rooms])
    awaiting, expiring, agreed, quiet = [], [], [], []
    for r in rooms:
        p = latest.get(r.id)
        if p is not None and p.is_live(now):
            row = dict(room=r, p=p, who=queries.label_for(r, p.author, None))
            awaiting.append(row)
            if p.firmness == "firm" and p.expires_at is not None and p.expires_at <= now + dt.timedelta(hours=24):
                expiring.append(row)
        elif p is not None and p.status == "accepted" and not r.revealed:
            agreed.append(dict(room=r, p=p, who=queries.label_for(r, r.buyer, None)))
        elif (p is None and r.stage == "inquiry"
              and (r.last_message_at or r.created_at) <= now - dt.timedelta(hours=24)):  # no activity for a day
            quiet.append(dict(room=r, p=None, who=queries.label_for(r, r.buyer, None)))
    expiring.sort(key=lambda row: row["p"].expires_at)
    awaiting.sort(key=lambda row: (row["p"].expires_at is None, row["p"].expires_at or now))
    # most recently gone quiet first: those inquiries are still warm enough to follow up
    quiet.sort(key=lambda row: row["room"].last_message_at or row["room"].created_at, reverse=True)
    queues = dict(awaiting=awaiting, expiring=expiring, agreed=agreed, quiet=quiet)
    out = {name: rows[:QUEUE_SHOWN] for name, rows in queues.items()}
    out["totals"] = {name: len(rows) for name, rows in queues.items()}
    return out
