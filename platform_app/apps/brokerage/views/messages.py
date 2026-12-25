"""Messages: one iPhone-style list of direct texts and deal rooms, the chat page and live updates.

    messages     GET  /brokerage/messages             threads and deal rooms, newest activity first (?q)
    message_new  GET  /brokerage/messages/new         "To:" picker over the people I already know
    message_to   GET  /brokerage/messages/to/<id>     open (or start) the thread with one of them
    thread       GET  /brokerage/t/<id>               the chat (last 200 texts, ?before=<id> loads earlier)
    thread_send  POST /brokerage/t/<id>/send          one text; idempotent on client_token
    thread_poll  GET  /brokerage/t/<id>/poll?after=   newer bubbles plus the read receipt, or 204
    unread       GET  /brokerage/unread               badge count for the Messages tab (JSON)

Who may text whom is queries.can_text: people who already know each other, so a thread shows real
names and may carry phone numbers. Deal rooms keep their own anonymity rules (queries.label_for)
everywhere they appear here. static/brk-live.js polls, sends and keeps the badge fresh; every page
also works with JavaScript off (plain form post, then refresh).
"""
from __future__ import annotations

import datetime as dt
import re

from flask import abort, flash, jsonify, make_response, redirect, render_template, request, url_for
from markupsafe import Markup, escape
from sqlalchemy import case, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from platform_app.apps.brokerage import access, queries, samples
from platform_app.apps.brokerage.access import member_required
from platform_app.apps.brokerage.models.listing import Listing
from platform_app.apps.brokerage.models.member import Member
from platform_app.apps.brokerage.models.room import Message, Room
from platform_app.apps.brokerage.models.thread import Thread, ThreadMessage
from platform_app.apps.brokerage.views import bp
from platform_app.core.extensions import db
from platform_app.core.utils import active_display_tz, to_local, utcnow

LIST_MAX = 100            # rows on the Messages list (threads and rooms together)
PICKER_MAX = 200          # people on the "To:" picker
SHOWN = 200               # texts on the chat page, and at most per poll
WINDOW_MAX = 2000         # texts on one page after "Load earlier" (the newest are kept)
PREVIEW_CHARS = 60
TEXT_MAX = 2000
RATE_PER_MINUTE = 30      # texts one member may send in any 60 seconds
RATE_WINDOW = dt.timedelta(seconds=60)
RUN_GAP = 120             # seconds: same sender within this joins one run of bubbles
DIVIDER_GAP = 15 * 60     # seconds: a longer pause gets a centered time line
_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{8,40}")
_ID_RE = re.compile(r"[0-9]{1,10}")
LIVE_HEADER = "brk-live"  # X-Requested-With value sent by brk-live.js


# --- time labels (the display time zone, as the localtime filter uses) ---------------------------
def _local(when):
    return to_local(when, active_display_tz())


def _clock(loc) -> str:
    return f"{loc.hour % 12 or 12}:{loc.minute:02d} {'AM' if loc.hour < 12 else 'PM'}"


def _days_ago(loc, now) -> int:
    return max(0, (_local(now or utcnow()).date() - loc.date()).days)


@bp.app_template_filter("brk_when")
def when_short(when, now=None) -> str:
    """List time: Today 2:14 PM, Yesterday, Mon, 12/18/26."""
    if when is None:
        return ""
    loc = _local(when)
    days = _days_ago(loc, now)
    if days == 0:
        return f"Today {_clock(loc)}"
    if days == 1:
        return "Yesterday"
    if days < 7:
        return loc.strftime("%a")
    return f"{loc.month}/{loc.day}/{loc.year % 100:02d}"


@bp.app_template_filter("brk_when_long")
def when_long(when, now=None) -> str:
    """Time line between bubbles: Today 2:14 PM, Yesterday 2:14 PM, Monday 2:14 PM,
    Thu, Dec 18 at 2:14 PM (with the year when it is not this year)."""
    if when is None:
        return ""
    loc = _local(when)
    days = _days_ago(loc, now)
    if days == 0:
        return f"Today {_clock(loc)}"
    if days == 1:
        return f"Yesterday {_clock(loc)}"
    if days < 7:
        return f"{loc.strftime('%A')} {_clock(loc)}"
    if loc.year == _local(now or utcnow()).year:
        return f"{loc.strftime('%a, %b')} {loc.day} at {_clock(loc)}"
    return f"{loc.strftime('%b')} {loc.day}, {loc.year} at {_clock(loc)}"


def _read_label(when, now=None) -> str:
    loc = _local(when)
    return f"Read {_clock(loc)}" if _days_ago(loc, now) == 0 else f"Read {when_short(when, now)}"


# --- text helpers -----------------------------------------------------------------------------------
# http(s) links in text that is already HTML-escaped. A link stops at white space and at an
# escaped quote or angle bracket, so it can never leave the href attribute.
_LINK_RE = re.compile(r"\bhttps?://(?:(?!&(?:#34|#39|#x27|quot|lt|gt);)[^\s<>\"'])+", re.I)
_TRAILING = ".,;:!?)"
_ENTITY_END = re.compile(r"&#?[A-Za-z0-9]+;$")


@bp.app_template_filter("brk_linkify")
def linkify(text) -> Markup:
    """Escape first, then turn http(s) links into safe anchors (new tab, no referrer)."""
    escaped = str(escape(text or ""))

    def anchor(match):
        url, tail = match.group(0), ""
        while url and url[-1] in _TRAILING and not (url[-1] == ")" and url.count("(") >= url.count(")")):
            if url[-1] == ";" and _ENTITY_END.search(url):
                break  # the end of an escaped character such as &amp;
            url, tail = url[:-1], url[-1] + tail
        if "://" not in url or url.endswith("://"):
            return match.group(0)
        return f'<a href="{url}" rel="noopener noreferrer" target="_blank">{url}</a>{tail}'

    return Markup(_LINK_RE.sub(anchor, escaped))


@bp.app_template_filter("brk_initials")
def initials(name) -> str:
    words = [w for w in re.split(r"\s+", (name or "").strip()) if w[:1].isalnum()]
    if not words:
        return "?"
    picked = words[0][:1] + (words[-1][:1] if len(words) > 1 else "")
    return picked.upper()


def _preview(text) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= PREVIEW_CHARS else text[:PREVIEW_CHARS - 1].rstrip() + "\u2026"


def _id_value(raw):
    """A non-negative id from a form or query value (plain ASCII digits, in range), else None."""
    if not isinstance(raw, str) or not _ID_RE.fullmatch(raw):
        return None
    value = int(raw)
    return value if value <= access.ID_MAX else None


def _int_arg(name):
    return _id_value(request.args.get(name, ""))


@bp.app_template_global("brk_textable_phones")
def textable_phones() -> dict:
    """{phone_e164: member id} for every member the signed-in member may text (queries.can_text),
    in a fixed number of queries (the contacts list puts a Message button on those rows)."""
    me = access.current_member()
    if me is None or not me.is_active_member:
        return {}
    ids = queries.known_member_ids(me)
    if not ids:
        return {}
    rows = db.session.execute(
        db.select(Member.phone_e164, Member.id).where(Member.workspace_id == me.workspace_id, Member.id.in_(ids))).all()
    return {phone: member_id for phone, member_id in rows}


# --- the Messages list ------------------------------------------------------------------------------
def _newest(model, key, ids) -> dict:
    """{parent id: newest row} for messages of `model` grouped by `key`, in one query."""
    if not ids:
        return {}
    newest = (db.select(db.func.max(model.id))
              .where(model.workspace_id == access.workspace_id(), key.in_(ids)).group_by(key))
    rows = db.session.execute(db.select(model).where(model.id.in_(newest))).scalars().all()
    return {getattr(r, key.key): r for r in rows}


def _other_id_expr(me):
    return case((Thread.member_a_id == me.id, Thread.member_b_id), else_=Thread.member_a_id)


def _thread_rows(me, q) -> list[dict]:
    """Threads with at least one text (opening a chat and leaving adds no row, as on a phone)."""
    has_text = (db.select(ThreadMessage.id).where(ThreadMessage.thread_id == Thread.id)
                .correlate(Thread).exists())
    stmt = (queries.threads_for(me).where(has_text)
            .options(selectinload(Thread.member_a), selectinload(Thread.member_b)))
    if q:
        stmt = stmt.join(Member, Member.id == _other_id_expr(me)).where(
            Member.display_name.icontains(q, autoescape=True))
    threads = db.session.execute(stmt.limit(LIST_MAX)).scalars().all()
    last = _newest(ThreadMessage, ThreadMessage.thread_id, [t.id for t in threads])
    unread = queries.unread_thread_ids(me)
    rows = []
    for t in threads:
        other = t.other(me)
        msg = last.get(t.id)
        rows.append(dict(kind="thread", key=f"t{t.id}", href=url_for("brokerage.thread", thread_id=t.id),
                         name=other.display_name, initials=initials(other.display_name), ref=None,
                         preview=_preview(msg.body) if msg else "", system=False,
                         when=t.last_message_at or t.created_at, unread=t.id in unread,
                         paused=not other.is_active_member, id=t.id))
    return rows


def _room_title(room, me) -> str:
    """The other side of the room as `me` may see it (never an identity still hidden)."""
    side = room.side_of(me)
    if side == "seller":
        others = [room.buyer]
    elif side == "buyer":
        others = [room.seller]
    else:  # the room's broker sees both sides
        others = [room.seller, room.buyer]
    return " \u00b7 ".join(queries.label_for(room, m, me) for m in others if m is not None)


def _room_rows(me, q) -> list[dict]:
    stmt = queries.rooms_for(me).options(selectinload(Room.listing), selectinload(Room.buyer),
                                         selectinload(Room.seller), selectinload(Room.broker))
    if q:
        stmt = stmt.join(Listing, Listing.id == Room.listing_id).where(Listing.ref.icontains(q, autoescape=True))
    rooms = db.session.execute(stmt.limit(LIST_MAX)).scalars().all()
    last = _newest(Message, Message.room_id, [r.id for r in rooms])
    unread = queries.unread_room_ids(me)
    rows = []
    for r in rooms:
        msg = last.get(r.id)
        rows.append(dict(kind="room", key=f"r{r.id}", href=url_for("brokerage.room", room_id=r.id),
                         name=_room_title(r, me), initials=None, ref=r.listing.ref,
                         preview=_preview(msg.body) if msg else "", system=msg is None or msg.kind == "system",
                         when=r.last_message_at or r.created_at, unread=r.id in unread, paused=False, id=r.id))
    return rows


@bp.get("/messages")
@member_required
def messages():
    me = access.current_member()
    q = (request.args.get("q") or "").strip()[:80]
    rows = _thread_rows(me, q) + _room_rows(me, q)
    rows.sort(key=lambda row: (row["when"], row["kind"] == "thread", row["id"]), reverse=True)
    more = len(rows) > LIST_MAX
    return render_template("brokerage/messages/list.html", member=me, rows=rows[:LIST_MAX], q=q, more=more,
                           limit=LIST_MAX)


# --- a new message ----------------------------------------------------------------------------------
@bp.get("/messages/new")
@member_required
def message_new():
    me = access.current_member()
    q = (request.args.get("q") or "").strip()[:80]
    ids = queries.known_member_ids(me)
    details = queries.details_member_ids(me)
    people, more = [], False
    if ids:
        stmt = access.scoped(Member).where(Member.id.in_(ids), Member.status == "active")
        if q:  # company only matches for people whose details this member may see
            stmt = stmt.where(or_(Member.display_name.icontains(q, autoescape=True),
                                  db.and_(Member.id.in_(details or {-1}),
                                          Member.company.icontains(q, autoescape=True))))
        people = db.session.execute(
            stmt.order_by(db.func.lower(Member.display_name), Member.id).limit(PICKER_MAX + 1)).scalars().all()
        more = len(people) > PICKER_MAX
        people = people[:PICKER_MAX]
    return render_template("brokerage/messages/new.html", member=me, people=people, q=q, more=more,
                           details=details)


@bp.get("/messages/to/<int:member_id>")
@member_required
def message_to(member_id):
    me = access.current_member()
    other = access.get_or_404(Member, member_id)
    samples.reject_member(other)
    if not queries.can_text(me, other):
        abort(404)
    try:
        thread = queries.thread_between(me, other, create=True)
        db.session.commit()
    except IntegrityError:
        # Both people tapped at once: the other request made the thread first.
        db.session.rollback()
        thread = queries.thread_between(me, other)
        if thread is None:
            raise
    return redirect(url_for("brokerage.thread", thread_id=thread.id))


# --- bubbles ----------------------------------------------------------------------------------------
def _scoped_texts(thread):
    return db.select(ThreadMessage).where(ThreadMessage.workspace_id == thread.workspace_id,
                                          ThreadMessage.thread_id == thread.id)


def _before(thread, first_id):
    """The text just before `first_id` (to group the first bubble of a batch), or None."""
    return db.session.execute(
        _scoped_texts(thread).where(ThreadMessage.id < first_id).order_by(ThreadMessage.id.desc()).limit(1)
    ).scalar()


def _bubbles(texts, me, prev=None, now=None) -> list[dict]:
    """View rows for _bubbles.html. `cont` joins a bubble to the run above it (same sender within
    RUN_GAP); `divider` is the centered time line after a pause (and above the first bubble)."""
    now = now or utcnow()
    out = []
    for m in texts:
        gap = (m.created_at - prev.created_at).total_seconds() if prev is not None else None
        mine = m.sender_id == me.id
        out.append(dict(
            id=m.id, mine=mine, html=linkify(m.body), token=m.client_token if mine else None,
            cont=gap is not None and prev.sender_id == m.sender_id and gap <= RUN_GAP,
            divider=when_long(m.created_at, now) if gap is None or gap > DIVIDER_GAP else None,
            iso=m.created_at.isoformat() + "Z", title=when_long(m.created_at, now),
            ts=int(m.created_at.replace(tzinfo=dt.timezone.utc).timestamp() * 1000)))
        prev = m
    return out


def _receipt(thread, me, now=None) -> str:
    """Under my last text: "Delivered", or "Read 2:14 PM" once the other person opened it."""
    sent_at = db.session.execute(
        db.select(ThreadMessage.created_at).where(ThreadMessage.workspace_id == thread.workspace_id,
                                                  ThreadMessage.thread_id == thread.id,
                                                  ThreadMessage.sender_id == me.id)
        .order_by(ThreadMessage.id.desc()).limit(1)).scalar()
    if sent_at is None:
        return ""
    other_read = thread.b_read_at if me.id == thread.member_a_id else thread.a_read_at
    if other_read is not None and other_read >= sent_at:
        return _read_label(other_read, now)
    return "Delivered"


def _newer(thread, after) -> list:
    """Texts after id `after` (the newest SHOWN of them), oldest first."""
    stmt = _scoped_texts(thread)
    if after:
        stmt = stmt.where(ThreadMessage.id > after)
    rows = db.session.execute(stmt.order_by(ThreadMessage.id.desc()).limit(SHOWN)).scalars().all()
    return rows[::-1]


def _bubbles_response(thread, me, texts, last_id, status=200):
    """The bubbles partial with X-Last-Id and X-Receipt (what brk-live.js reads)."""
    rows = _bubbles(texts, me, _before(thread, texts[0].id) if texts else None)
    html = render_template("brokerage/messages/_bubbles.html", bubbles=rows, other=thread.other(me))
    resp = make_response(html, status)
    resp.headers["X-Last-Id"] = str(last_id)
    resp.headers["X-Receipt"] = _receipt(thread, me)
    resp.headers["Cache-Control"] = "no-store"
    return resp


# --- the chat -----------------------------------------------------------------------------------------
def _window(thread, before):
    """(texts, more): the last SHOWN texts, or with ?before=<id> also the SHOWN texts before it."""
    base = _scoped_texts(thread)
    if before is None:
        rows = db.session.execute(base.order_by(ThreadMessage.id.desc()).limit(SHOWN + 1)).scalars().all()
        return rows[:SHOWN][::-1], len(rows) > SHOWN
    older = db.session.execute(
        base.where(ThreadMessage.id < before).order_by(ThreadMessage.id.desc()).limit(SHOWN + 1)).scalars().all()
    start = older[:SHOWN][-1].id if older else before
    rows = db.session.execute(
        base.where(ThreadMessage.id >= start).order_by(ThreadMessage.id.desc()).limit(WINDOW_MAX)).scalars().all()
    return rows[::-1], len(older) > SHOWN


@bp.get("/t/<int:thread_id>")
@member_required
def thread(thread_id):
    me = access.current_member()
    t = queries.thread_or_404(thread_id, me)
    other = t.other(me)
    t.mark_read(me)
    db.session.commit()
    texts, more = _window(t, _int_arg("before") or None)
    bubbles = _bubbles(texts, me)
    mine = [i for i, b in enumerate(bubbles) if b["mine"]]
    return render_template(
        "brokerage/messages/thread.html", member=me, thread=t, other=other, bubbles=bubbles,
        receipt_at=mine[-1] + 1 if mine else 0, more=more, first_id=texts[0].id if texts else 0, last_id=texts[-1].id if texts else 0,
        receipt=_receipt(t, me), can_send=other.is_active_member, text_max=TEXT_MAX,
        details=queries.may_see_details(me, other), they_see_details=queries.may_see_details(other, me),
        page_token=access.new_token()[:32], sms_href=access.sms_href)


def _refuse(t, text, status, live):
    if live:
        resp = make_response(text, status)
        resp.headers["Content-Type"] = "text/plain; charset=utf-8"
        resp.headers["Cache-Control"] = "no-store"
        return resp
    flash(text, "error")
    return redirect(url_for("brokerage.thread", thread_id=t.id, _anchor="compose"))


def _sent(t, me, msg, live):
    """The answer to a stored (or already stored) text."""
    if not live:
        return redirect(url_for("brokerage.thread", thread_id=t.id, _anchor="compose"))
    after = _id_value(request.form.get("after", ""))
    texts = _newer(t, after) if after is not None else []
    if msg.id not in {m.id for m in texts}:
        texts = [msg]
    return _bubbles_response(t, me, texts, max(m.id for m in texts))


def _with_token(t, token):
    """The text of this thread stored with `token`, or None."""
    if not token:
        return None
    return db.session.execute(_scoped_texts(t).where(ThreadMessage.client_token == token)).scalar()


@bp.post("/t/<int:thread_id>/send")
@member_required
def thread_send(thread_id):
    me = access.current_member()
    t = queries.thread_or_404(thread_id, me)
    live = request.headers.get("X-Requested-With") == LIVE_HEADER
    token = (request.form.get("client_token") or "").strip()
    token = token if _TOKEN_RE.fullmatch(token) else None
    existing = _with_token(t, token)
    if existing is not None and existing.sender_id == me.id:  # a retry or a double tap: already stored
        return _sent(t, me, existing, live)
    if existing is not None:
        token = None  # the other person's text carries this token; store this one without it
    if not t.other(me).is_active_member:
        return _refuse(t, "This account is paused, so texts cannot be sent.", 409, live)
    body = (request.form.get("body") or "").strip()
    if not body:
        return _refuse(t, "Write a message first.", 400, live)
    if len(body) > TEXT_MAX:
        return _refuse(t, f"Keep texts under {TEXT_MAX:,} characters.", 400, live)
    now = utcnow()
    recent = db.session.execute(
        db.select(db.func.count(ThreadMessage.id)).where(
            ThreadMessage.workspace_id == t.workspace_id, ThreadMessage.sender_id == me.id,
            ThreadMessage.created_at > now - RATE_WINDOW)).scalar()
    if recent >= RATE_PER_MINUTE:
        return _refuse(t, "You are sending texts very fast. Wait a minute, then try again.", 429, live)
    msg = ThreadMessage(workspace_id=t.workspace_id, thread_id=t.id, sender_id=me.id, body=body,
                        client_token=token, created_at=now)
    db.session.add(msg)
    t.last_message_at = now
    t.mark_read(me, now)
    try:
        db.session.commit()
    except IntegrityError:
        # The same client_token arrived twice at once: the other request stored it.
        db.session.rollback()
        msg = _with_token(t, token)
        if msg is None or msg.sender_id != me.id:
            raise
    return _sent(t, me, msg, live)


@bp.get("/t/<int:thread_id>/poll")
@member_required
def thread_poll(thread_id):
    """Texts after ?after=<id>, plus X-Last-Id and X-Receipt. With nothing newer and the receipt
    the page shows (?receipt=) unchanged, 204 and no body."""
    me = access.current_member()
    t = queries.thread_or_404(thread_id, me)
    after = _int_arg("after") or 0
    texts = _newer(t, after)
    newest_theirs = db.session.execute(
        db.select(db.func.max(ThreadMessage.created_at)).where(
            ThreadMessage.workspace_id == t.workspace_id, ThreadMessage.thread_id == t.id,
            ThreadMessage.sender_id != me.id)).scalar()
    my_read = t.read_at_for(me)
    if newest_theirs is not None and (my_read is None or newest_theirs > my_read):
        t.mark_read(me)
        db.session.commit()
    known = request.args.get("receipt")
    if not texts and (known is None or known == _receipt(t, me)):
        resp = make_response("", 204)
        resp.headers["Cache-Control"] = "no-store"
        return resp
    return _bubbles_response(t, me, texts, texts[-1].id if texts else after)


@bp.get("/unread")
@member_required
def unread():
    """Badge count for the Messages tab (polled by brk-live.js)."""
    resp = jsonify(unread=queries.unread_total(access.current_member()))
    resp.headers["Cache-Control"] = "no-store"
    return resp

