"""Deal rooms: "I'm interested", the inbox, messages (polled with htmx), the mutual reveal,
stage changes and documents.

Who does what in a room (room.side_of(member)):

    buyer, seller   read, post, agree to reveal, share documents after the reveal
    broker          read, post, share documents after the reveal (named to both sides from the start)
    manager         reads every room with real identities ("Manager view"); no posting, no reveal;
                    may decline, move to contract, close and share documents

Stage moves (anything else is 400):
    seller or manager            inquiry / negotiating -> declined
    buyer, seller or manager     revealed -> contract   (listing becomes under_contract)
    seller or manager            contract -> closed     (listing becomes closed)
The seller's first message moves inquiry -> negotiating; both reveals move to revealed.

Every lookup goes through queries.room_or_404 / access.get_or_404 / access.scoped, so a room
of someone else is a 404, never a hint that it exists.
"""
from __future__ import annotations

import os

from flask import abort, flash, redirect, render_template, request, send_file, url_for
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from platform_app.apps.brokerage import access, constants, queries, uploads
from platform_app.apps.brokerage.access import member_required
from platform_app.apps.brokerage.models.listing import Share
from platform_app.apps.brokerage.models.room import Document, Message, Room, RoomRead
from platform_app.apps.brokerage.views import bp
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

INBOX_ROWS = 100
MESSAGES_SHOWN = 200
SNIPPET_CHARS = 60
UPLOAD_SLACK_BYTES = 64 * 1024   # multipart headers and the CSRF field on top of the file
CLOSED_STAGES = ("declined", "closed")
BOTH_REVEALED = ("Both sides agreed. Names and phone numbers are now shown to you both. "
                 "You can share documents below.")
BOTH_REVEALED_WITH_BROKER = ("Both sides agreed. Names, phone numbers and companies are now shown to the buyer, "
                             "the seller and the buyer's broker. You can share documents below.")


# --- small helpers ---------------------------------------------------------------------------
def _room_url(room, anchor=None) -> str:
    return url_for("brokerage.room", room_id=room.id, _anchor=anchor)


def _is_party(room, member) -> bool:
    return member is not None and member.id in room.party_ids()


def _parties(room) -> list:
    return [m for m in (room.seller, room.buyer, room.broker) if m is not None]


def _actor_name(room, member) -> str:
    """How a stored system line names `member`: the anonymous room label ("Buyer K7F2"; a broker
    by name, as everywhere), or "The brokerage" for a manager who is not in the room."""
    if room.side_of(member) is None:
        return "The brokerage"
    return queries.label_for(room, member, None)


def _who(room, member, viewer) -> str:
    """queries.label_for, except that a manager acting in a room they are not part of shows as
    "The brokerage" to the parties (managers still see the name)."""
    if member is not None and room.side_of(member) is None and not viewer.is_manager:
        return "The brokerage"
    return queries.label_for(room, member, viewer)


def _system(room, text, now=None) -> None:
    now = now or utcnow()
    db.session.add(Message(workspace_id=room.workspace_id, room_id=room.id, sender_id=None, kind="system",
                           body=text, created_at=now))
    room.last_message_at = now


def _notify_others(room, actor, title, body) -> None:
    url = _room_url(room)
    for party in _parties(room):
        if party.id != actor.id:
            access.notify(party, title, body, url)


def _locked(room) -> Room:
    """`room` read again under a write lock, so two taps at the same moment cannot both act on the
    old state. Postgres locks the row with FOR UPDATE. SQLite ignores FOR UPDATE and takes its write
    lock only at a transaction's first write, so a no-op UPDATE of the row comes first: a second
    request waits there until the first commits, and every read after it sees that commit."""
    db.session.execute(
        db.update(Room).where(Room.id == room.id, Room.workspace_id == room.workspace_id)
        .values(updated_at=Room.updated_at).execution_options(synchronize_session=False))
    return db.session.execute(
        db.select(Room).where(Room.id == room.id, Room.workspace_id == room.workspace_id).with_for_update()
        .execution_options(populate_existing=True)).scalar_one()


def _mark_read(room, member) -> None:
    if _is_party(room, member):
        queries.mark_room_read(room, member)


def _reveal_audience(room, side) -> str:
    """Who sees the name, phone and company of `side` (buyer or seller) once both sides agree: the
    other side, plus the room's broker when there is one. The broker is the buyer's, named by role."""
    other = "the seller" if side == "buyer" else "the buyer"
    if room.broker_id is None:
        return other
    return other + (" and your broker" if side == "buyer" else " and the buyer's broker")


def _htmx() -> bool:
    return bool(request.headers.get("HX-Request"))


def _snippet(text) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= SNIPPET_CHARS else text[:SNIPPET_CHARS - 1].rstrip() + "\u2026"


def _size(n) -> str:
    n = int(n or 0)
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.1f} MB"
    return f"{max(1, (n + 1023) // 1024)} KB"


def _moves(room, member) -> list[str]:
    """Stages `member` may move `room` to right now."""
    side = room.side_of(member)
    boss = member.is_manager
    if room.stage in ("inquiry", "negotiating"):
        return ["declined"] if side == "seller" or boss else []
    if room.stage == "revealed":
        return ["contract"] if side in ("buyer", "seller") or boss else []
    if room.stage == "contract":
        return ["closed"] if side == "seller" or boss else []
    return []


# --- "I'm interested" ------------------------------------------------------------------------
def _find_room(listing_id, buyer_id):
    return db.session.execute(access.scoped(Room).filter_by(listing_id=listing_id, buyer_id=buyer_id)).scalar()


def _broker_for(listing, member):
    """The broker who brought `member` to `listing`: the broker who invited this member onto the
    platform, when that broker shared this listing with them. A share from anyone else attaches
    nobody, so a broker cannot put themselves into a stranger's deal rooms by sharing ahead of
    time. A broker who opens interest is the buyer side, so has no broker."""
    if member.role == "broker" or not member.invited_by_id or member.invited_by_id == listing.owner_id:
        return None
    share = db.session.execute(
        access.scoped(Share)
        .where(Share.listing_id == listing.id, Share.to_member_id == member.id,
               Share.from_id == member.invited_by_id)
        .order_by(Share.created_at.desc(), Share.id.desc()).limit(1)).scalar()
    return share.from_id if share is not None else None


def _create_room(listing, member) -> Room:
    now = utcnow()
    room = Room(workspace_id=listing.workspace_id, listing_id=listing.id, buyer_id=member.id,
                seller_id=listing.owner_id, broker_id=_broker_for(listing, member), stage="inquiry",
                created_at=now)
    db.session.add(room)
    db.session.flush()
    buyer_label = queries.label_for(room, member, None)
    _system(room, f"{buyer_label} is interested in {listing.ref}.", now)
    queries.mark_room_read(room, member)
    url = _room_url(room)
    energy = constants.label(constants.ENERGY_TYPES, listing.energy_type, None)
    access.notify(room.seller, f"New interest in {listing.ref}",
                  f"{buyer_label} wants to talk about your {energy} deal. Open the deal room to reply.", url)
    if room.broker is not None:
        access.notify(room.broker, f"Your contact is interested in {listing.ref}",
                      f"{buyer_label} opened a deal room. You are in it too.", url)
    return room


@bp.post("/deals/<ref>/interest")
@member_required
def room_open(ref):
    member = access.current_member()
    listing = queries.listing_by_ref_or_404(ref)
    if listing.status != "active" or not queries.can_view_listing(member, listing):
        abort(404)
    if listing.owner_id == member.id:
        abort(403)
    if member.role not in ("buyer", "broker") and not member.is_manager:
        abort(403)
    listing_id, member_id = listing.id, member.id
    existing = _find_room(listing_id, member_id)
    if existing is not None:
        return redirect(_room_url(existing))
    try:
        room = _create_room(listing, member)
        db.session.commit()
    except IntegrityError:
        # Two taps at once: the other request made the room first. Go to that one.
        db.session.rollback()
        existing = _find_room(listing_id, member_id)
        if existing is None:
            raise
        return redirect(_room_url(existing))
    if room.broker_id is None:
        flash("You are in the deal room. Say hello. Names stay hidden until you both agree.", "success")
    else:
        flash("You are in the deal room. Say hello. Names stay hidden until you and the seller both agree. "
              f"Then {_reveal_audience(room, 'buyer')} see yours.", "success")
    return redirect(_room_url(room))


# --- inbox -------------------------------------------------------------------------------------
def _last_messages(room_ids) -> dict:
    if not room_ids:
        return {}
    newest = (db.select(db.func.max(Message.id))
              .where(Message.workspace_id == access.workspace_id(), Message.room_id.in_(room_ids))
              .group_by(Message.room_id))
    rows = db.session.execute(db.select(Message).where(Message.id.in_(newest))).scalars().all()
    return {m.room_id: m for m in rows}


def _inbox_who(room, member) -> str:
    side = room.side_of(member)
    if side == "seller":
        others = [room.buyer]
    elif side == "buyer":
        others = [room.seller]
    else:  # the broker, or a manager looking at all rooms: both sides
        others = [room.seller, room.buyer]
    return " \u00b7 ".join(queries.label_for(room, m, member) for m in others)


@bp.get("/inbox")
@member_required
def inbox():
    member = access.current_member()
    show_all = bool(member.is_manager and request.args.get("all") == "1")
    if show_all:
        stmt = access.scoped(Room).order_by(db.func.coalesce(Room.last_message_at, Room.created_at).desc(),
                                            Room.id.desc())
    else:
        stmt = queries.rooms_for(member)
    stmt = stmt.options(selectinload(Room.listing), selectinload(Room.buyer), selectinload(Room.seller),
                        selectinload(Room.broker)).limit(INBOX_ROWS)
    rooms = db.session.execute(stmt).scalars().all()
    last = _last_messages([r.id for r in rooms])
    unread = queries.unread_room_ids(member)
    from platform_app.apps.brokerage.views.negotiate import latest_by_room, terms_state
    latest = latest_by_room([r.id for r in rooms])
    rows = []
    for r in rooms:
        msg = last.get(r.id)
        rows.append(dict(room=r, who=_inbox_who(r, member), unread=r.id in unread,
                         snippet=_snippet(msg.body) if msg is not None and msg.kind != "proposal" else "",
                         system=msg is not None and msg.kind == "system",
                         proposal=latest.get(r.id), terms=terms_state(r, latest.get(r.id), member)))
    return render_template("brokerage/rooms/inbox.html", member=member, rows=rows, show_all=show_all,
                           limit=INBOX_ROWS)


# --- the room ------------------------------------------------------------------------------------
def _messages_context(room, viewer) -> dict:
    rows = db.session.execute(
        db.select(Message).where(Message.workspace_id == room.workspace_id, Message.room_id == room.id)
        .order_by(Message.id.desc()).limit(MESSAGES_SHOWN + 1)).scalars().all()
    more = len(rows) > MESSAGES_SHOWN
    rows = rows[:MESSAGES_SHOWN][::-1]
    names = {m.id: queries.label_for(room, m, viewer) for m in _parties(room)}
    for msg in rows:
        if msg.sender_id is not None and msg.sender_id not in names:
            names[msg.sender_id] = _who(room, msg.sender, viewer)
    from platform_app.apps.brokerage.views.negotiate import cards
    return dict(messages=rows, names=names, last_id=rows[-1].id if rows else 0, more=more,
                proposal_cards=cards(room, viewer) if any(m.kind == "proposal" for m in rows) else {})


def _room_context(room, member) -> dict:
    party = _is_party(room, member)
    side = room.side_of(member)
    roles = {"seller": "Seller", "buyer": "Buyer", "broker": "Broker"}
    parties = [(roles[room.side_of(p)], p, queries.label_for(room, p, member)) for p in _parties(room)]
    other_side = {"buyer": "seller", "seller": "buyer"}.get(side)
    documents = []
    if room.revealed:
        docs = db.session.execute(
            access.scoped(Document).where(Document.room_id == room.id).order_by(Document.id)).scalars().all()
        documents = [dict(doc=d, size=_size(d.size_bytes), who=_who(room, d.uploader, member)) for d in docs]
    return dict(
        room=room, listing=room.listing, member=member, side=side, party=party, parties=parties,
        manager_view=bool(member.is_manager and not party),
        show_ids=bool(room.revealed or member.is_manager),
        can_post=party and room.stage not in CLOSED_STAGES,
        can_reveal=side in ("buyer", "seller") and not room.revealed and room.stage != "declined",
        i_agreed=(room.buyer_reveal_at if side == "buyer" else room.seller_reveal_at) is not None,
        other_agreed=(room.seller_reveal_at if side == "buyer" else room.buyer_reveal_at) is not None,
        other_side=other_side, reveal_to=_reveal_audience(room, side) if other_side else "",
        moves=_moves(room, member),
        can_upload=room.revealed and (party or member.is_manager), upload_on=uploads.upload_dir() is not None,
        upload_limit=uploads.limit_text(), documents=documents, **_messages_context(room, member),
        **_negotiation(room, member))


def _negotiation(room, member) -> dict:
    from platform_app.apps.brokerage.views.negotiate import negotiation_context
    return negotiation_context(room, member)


@bp.get("/rooms/<int:room_id>")
@member_required
def room(room_id):
    member = access.current_member()
    room = queries.room_or_404(room_id, member)
    if _is_party(room, member):
        queries.mark_room_read(room, member)
        db.session.commit()
    return render_template("brokerage/rooms/room.html", **_room_context(room, member))


def _after_arg():
    try:
        value = int(request.args.get("after", ""))
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


@bp.get("/rooms/<int:room_id>/messages")
@member_required
def room_messages(room_id):
    """The message list only (htmx polls it every 10 seconds). With ?after=<last shown id> and
    nothing newer it answers 204, so the page does not redraw or jump."""
    member = access.current_member()
    room = queries.room_or_404(room_id, member)
    after = _after_arg()
    stale = False
    if after is not None:
        newer = db.session.execute(
            db.select(Message.kind).where(Message.workspace_id == room.workspace_id, Message.room_id == room.id,
                                          Message.id > after)).scalars().all()
        if not newer:
            return "", 204
        # a reveal, stage change, document or new terms: the rest of the page changed
        stale = "system" in newer or "proposal" in newer
    if _is_party(room, member):
        queries.mark_room_read(room, member)
        db.session.commit()
    return render_template("brokerage/rooms/_messages.html", room=room, member=member, stale=stale,
                           **_messages_context(room, member))


def _caught_up(room, member, previous_at) -> bool:
    """True when `member` had read everything before the new message, so one notification goes
    out per burst of messages instead of one per message."""
    if previous_at is None:
        return True
    read_at = db.session.execute(
        db.select(RoomRead.last_read_at).filter_by(room_id=room.id, member_id=member.id)).scalar()
    return read_at is not None and read_at >= previous_at


def _compose_refused(room, member, problem):
    if _htmx():
        # The draft stays in the box; the error shows above it.
        return render_template("brokerage/rooms/_messages.html", room=room, member=member, compose_error=problem,
                               **_messages_context(room, member))
    flash(problem, "error")
    return redirect(_room_url(room, "compose"))


@bp.post("/rooms/<int:room_id>/messages")
@member_required
def room_post(room_id):
    member = access.current_member()
    room = queries.room_or_404(room_id, member)
    if not _is_party(room, member):
        abort(403)
    body = (request.form.get("body") or "").strip()
    if room.stage in CLOSED_STAGES:
        return _compose_refused(room, member, "This room is closed, so no new messages can be sent.")
    if not body:
        return _compose_refused(room, member, "Write a message first.")
    if len(body) > constants.MESSAGE_MAX:
        return _compose_refused(room, member, f"Keep messages under {constants.MESSAGE_MAX:,} characters.")
    if not room.revealed and access.contact_info_in(body):
        return _compose_refused(room, member, access.CONTACT_INFO_ERROR)
    import datetime as _dt
    recent = db.session.execute(
        db.select(db.func.count()).select_from(Message)
        .where(Message.room_id == room.id, Message.sender_id == member.id,
               Message.created_at > utcnow() - _dt.timedelta(minutes=1))).scalar()
    if recent >= constants.ROOM_MESSAGES_PER_MINUTE:
        return _compose_refused(room, member, "That is a lot of messages at once. Wait a minute and try again.")
    previous_at = room.last_message_at
    others = [p for p in _parties(room) if p.id != member.id]
    to_tell = [p for p in others if _caught_up(room, p, previous_at)]
    now = utcnow()
    db.session.add(Message(workspace_id=room.workspace_id, room_id=room.id, sender_id=member.id, kind="text",
                           body=body, created_at=now))
    room.last_message_at = now
    if room.side_of(member) == "seller" and room.stage == "inquiry":
        room.stage = "negotiating"
    url = _room_url(room)
    for party in to_tell:
        access.notify(party, f"New message on {room.listing.ref}",
                      f"{queries.label_for(room, member, party)} sent you a message.", url)
    queries.mark_room_read(room, member)
    db.session.commit()
    if _htmx():
        return render_template("brokerage/rooms/_messages.html", room=room, member=member, compose_error="",
                               reset_compose=True, **_messages_context(room, member))
    return redirect(_room_url(room, "compose"))


# --- reveal and stage ----------------------------------------------------------------------------
@bp.post("/rooms/<int:room_id>/reveal")
@member_required
def room_reveal(room_id):
    member = access.current_member()
    room = queries.room_or_404(room_id, member)
    side = room.side_of(member)
    if side not in ("buyer", "seller"):
        abort(403)
    room = _locked(room)
    if room.stage == "declined":
        flash("This inquiry was declined, so names stay hidden.", "error")
        return redirect(_room_url(room))
    field = "buyer_reveal_at" if side == "buyer" else "seller_reveal_at"
    if getattr(room, field) is not None:
        flash("You already agreed to share who you are.", "success")
        return redirect(_room_url(room))
    now = utcnow()
    setattr(room, field, now)
    name = _actor_name(room, member)
    _system(room, f"{name} agreed to share who they are.", now)
    if room.revealed:
        if room.stage in ("inquiry", "negotiating"):
            room.stage = "revealed"
        _system(room, BOTH_REVEALED if room.broker_id is None else BOTH_REVEALED_WITH_BROKER, now)
        _notify_others(room, member, f"Names are shared on {room.listing.ref}",
                       "Both sides agreed. Open the deal room to see names, phone numbers and documents.")
        if room.broker_id is None:
            flash("Both sides agreed. Names and phone numbers are shown below.", "success")
        else:
            flash(f"Both sides agreed. You, {_reveal_audience(room, side)} now see each other's names, "
                  "phone numbers and companies.", "success")
    else:
        _notify_others(room, member, f"{name} wants to share names on {room.listing.ref}",
                       f"{name} agreed to share who they are. Agree in the deal room to see each other's names.")
        if room.broker_id is None:
            flash("Thanks. Names show as soon as the other side agrees too.", "success")
        else:
            other = "seller" if side == "buyer" else "buyer"
            flash(f"Thanks. Your name, phone and company go to {_reveal_audience(room, side)} as soon as the "
                  f"{other} agrees too.", "success")
    _mark_read(room, member)
    db.session.commit()
    return redirect(_room_url(room))


_MOVE_TEXT = {
    "declined": "{name} declined this inquiry. The room is now closed.",
    "contract": "{name} moved the deal to contract. The listing now shows as under contract.",
    "closed": "{name} marked the deal closed.",
}
_LISTING_STATUS_AFTER = {"contract": "under_contract", "closed": "closed"}


@bp.post("/rooms/<int:room_id>/stage")
@member_required
def room_stage(room_id):
    member = access.current_member()
    room = _locked(queries.room_or_404(room_id, member))
    target = (request.form.get("stage") or "").strip()
    if target not in _moves(room, member):
        abort(400, description="That move is not possible for this deal room right now.")
    listing = room.listing
    room.stage = target
    if target in _LISTING_STATUS_AFTER:
        listing.status = _LISTING_STATUS_AFTER[target]
    name = _actor_name(room, member)
    text = _MOVE_TEXT[target].format(name=name)
    _system(room, text)
    _notify_others(room, member, f"{listing.ref}: {constants.label(constants.ROOM_STAGES, target, None)}", text)
    _mark_read(room, member)
    db.session.commit()
    flash(_MOVE_TEXT[target].format(name="You"), "success")
    return redirect(_room_url(room))


# --- documents -----------------------------------------------------------------------------------
@bp.post("/rooms/<int:room_id>/documents")
@member_required
def doc_upload(room_id):
    member = access.current_member()
    room = queries.room_or_404(room_id, member)
    if not (_is_party(room, member) or member.is_manager):
        abort(403)
    if not room.revealed:
        abort(403)
    if uploads.upload_dir() is None:
        flash(uploads.OFF_MESSAGE, "error")
        return redirect(_room_url(room, "docs"))
    if (request.content_length or 0) > constants.UPLOAD_MAX_BYTES + UPLOAD_SLACK_BYTES:
        abort(413)
    count = db.session.execute(
        db.select(db.func.count()).select_from(Document).where(Document.room_id == room.id)).scalar()
    if count >= constants.ROOM_DOCS_MAX:
        flash(f"This deal room already has {constants.ROOM_DOCS_MAX} documents, the most it can hold.", "error")
        return redirect(_room_url(room, "docs"))
    try:
        doc = uploads.save(room, member, request.files.get("file"))
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(_room_url(room, "docs"))
    stored_name = doc.stored_name
    try:
        name = _actor_name(room, member)
        _system(room, f"{name} shared {doc.filename}.")
        _notify_others(room, member, f"New document on {room.listing.ref}", f"{name} shared {doc.filename}.")
        _mark_read(room, member)
        db.session.commit()
    except Exception:
        db.session.rollback()
        uploads.discard(stored_name)
        raise
    flash(f"Shared {doc.filename}.", "success")
    return redirect(_room_url(room, "docs"))


@bp.get("/documents/<int:doc_id>")
@member_required
def doc_download(doc_id):
    member = access.current_member()
    doc = access.get_or_404(Document, doc_id)
    room = queries.room_or_404(doc.room_id, member)
    if not room.revealed and not member.is_manager:
        abort(403)
    try:
        path = uploads.path_for(doc)
    except ValueError:
        abort(404)
    if not os.path.isfile(path):
        abort(404)
    resp = send_file(path, mimetype=constants.UPLOAD_TYPES[uploads.extension(doc)], as_attachment=True,
                     download_name=doc.filename, max_age=0)
    resp.headers["Cache-Control"] = "private, no-store"
    return resp
