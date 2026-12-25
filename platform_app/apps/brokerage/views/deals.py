"""Browse active deals with filters, and the deal detail page.

    /brokerage/deals          active listings; GET filters region, energy_type, qmin, qmax,
                              start_from, start_to, term_max, price_type, q; sort; page
    /brokerage/deals/<ref>    terms, details and the next step for this member (edit, open the
                              deal room, "I'm interested", share with contacts)

Nothing here names who posted a deal beyond the anonymous label (Seller K7F2). A filter value
that does not parse is ignored and shown as a small error.
"""
import math

from flask import abort, render_template, request, url_for
from sqlalchemy import String, func, or_

from platform_app.apps.brokerage import access, queries, samples
from platform_app.apps.brokerage.access import member_required
from platform_app.apps.brokerage.constants import (
    ENERGY_TYPES,
    PAGE_SIZE,
    PRICE_TYPES,
    REGIONS,
    SORTS,
    TERM_MONTHS_MAX,
    label,
)
from platform_app.apps.brokerage.listing_form import number_text, parse_date
from platform_app.apps.brokerage.models.listing import Listing, Share
from platform_app.apps.brokerage.models.room import Room
from platform_app.apps.brokerage.views import bp
from platform_app.core.extensions import db
from platform_app.core.numbers import NotFiniteError, parse_finite, parse_int
from platform_app.core.utils import to_local, utcnow

FILTERS = ("region", "energy_type", "qmin", "qmax", "start_from", "start_to", "term_max", "price_type", "q")
Q_MAX = 40
DEFAULT_SORT = "new"
NEARBY = 4  # other active listings of the same type and region on a deal page, for context only
_ORDER = {
    "new": (Listing.created_at.desc(), Listing.id.desc()),
    "start": (Listing.start_date.asc(), Listing.id.desc()),
    "big": (Listing.quantity.desc(), Listing.id.desc()),
    "small": (Listing.quantity.asc(), Listing.id.desc()),
}


def _qty(value: float) -> str:
    return f"{value:,.0f}" if value == int(value) else f"{value:,.2f}"


def _day(value) -> str:
    return f"{value:%b} {value.day}, {value.year}"


def read_filters(args):
    """(clean, text, errors, chips) from the query string. `clean` holds typed values of the
    filters that parsed, `text` what each input shows, `chips` short labels of active filters."""
    text = {name: (args.get(name) or "").strip() for name in FILTERS}
    text["q"] = text["q"][:Q_MAX]
    clean, errors, chips = {}, {}, []

    for name, choices in (("region", REGIONS), ("energy_type", ENERGY_TYPES), ("price_type", PRICE_TYPES)):
        if text[name] in {v for v, _ in choices}:
            clean[name] = text[name]
            chips.append(label(choices, text[name]))

    for name, words, chip in (("qmin", "Min size", "At least"), ("qmax", "Max size", "Up to")):
        if text[name]:
            try:
                clean[name] = parse_finite(number_text(text[name]), allow_negative=False, field=words)
                chips.append(f"{chip} {_qty(clean[name])}")
            except NotFiniteError:
                errors[name] = f"{words} was ignored: use a number like 5,000."

    for name, words, chip in (("start_from", "Start from", "Starts from"), ("start_to", "Start by", "Starts by")):
        if text[name]:
            day = parse_date(text[name])
            if day is None:
                errors[name] = f"{words} was ignored: not a date."
            else:
                clean[name] = day
                chips.append(f"{chip} {_day(day)}")

    if text["term_max"]:
        try:
            clean["term_max"] = parse_int(text["term_max"], min=1, max=TERM_MONTHS_MAX, field="term")
            chips.append(f"Up to {clean['term_max']} months")
        except NotFiniteError:
            errors["term_max"] = f"Max term was ignored: use 1 to {TERM_MONTHS_MAX} months."

    if text["q"]:
        clean["q"] = text["q"]
        chips.append(f'"{text["q"]}"')
    return clean, text, errors, chips


def browse_query(clean):
    """select(Listing) of active listings in the brokerage workspace matching `clean`."""
    stmt = samples.apply_listing(access.scoped(Listing).where(Listing.status == "active"))
    for name in ("region", "energy_type", "price_type"):
        if name in clean:
            stmt = stmt.where(getattr(Listing, name) == clean[name])
    if "qmin" in clean:
        stmt = stmt.where(Listing.quantity >= clean["qmin"])
    if "qmax" in clean:
        stmt = stmt.where(Listing.quantity <= clean["qmax"])
    if "start_from" in clean:
        stmt = stmt.where(Listing.start_date >= clean["start_from"])
    if "start_to" in clean:
        stmt = stmt.where(Listing.start_date <= clean["start_to"])
    if "term_max" in clean:
        stmt = stmt.where(Listing.term_months <= clean["term_max"])
    if "q" in clean:
        q = clean["q"].lower()
        point = func.coalesce(Listing.delivery_point, "", type_=String)
        stmt = stmt.where(or_(func.lower(Listing.ref, type_=String).contains(q, autoescape=True),
                              func.lower(point, type_=String).contains(q, autoescape=True)))
    return stmt


@bp.get("/deals")
@member_required
def deals():
    clean, text, errors, chips = read_filters(request.args)
    sort = request.args.get("sort", DEFAULT_SORT)
    if sort not in _ORDER:
        sort = DEFAULT_SORT
    stmt = browse_query(clean)
    total = db.session.execute(db.select(db.func.count()).select_from(stmt.subquery())).scalar()
    pages = max(1, math.ceil(total / PAGE_SIZE))
    try:
        page = parse_int(request.args.get("page", "1"), min=1, field="page")
    except NotFiniteError:
        page = 1
    page = min(page, pages)
    listings = db.session.execute(
        stmt.order_by(*_ORDER[sort]).limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE)).scalars().all()

    keep = {name: text[name] for name in FILTERS if name in clean}
    if sort != DEFAULT_SORT:
        keep["sort"] = sort

    def page_url(n):
        return url_for("brokerage.deals", **keep, **({"page": n} if n > 1 else {}))

    return render_template(
        "brokerage/deals/list.html", listings=listings, total=total, page=page, pages=pages,
        prev_url=page_url(page - 1) if page > 1 else None, next_url=page_url(page + 1) if page < pages else None,
        values=text, sort=sort, errors=errors, chips=chips, filtering=any(text.values()),
        sort_label=label(SORTS, sort))


@bp.get("/deals/<ref>")
@member_required
def deal(ref):
    member = access.current_member()
    listing = queries.listing_by_ref_or_404(ref)
    if not queries.can_view_listing(member, listing):
        abort(404)

    unseen = db.session.execute(
        access.scoped(Share).where(Share.listing_id == listing.id, Share.to_member_id == member.id,
                                   Share.seen_at.is_(None))).scalars().all()
    if unseen:
        now = utcnow()
        for share in unseen:
            share.seen_at = now
        db.session.commit()

    is_owner = listing.owner_id == member.id
    can_edit = queries.can_edit_listing(member, listing)
    interested = 0
    if can_edit:
        interested = db.session.execute(
            db.select(db.func.count(Room.id))
            .where(Room.workspace_id == access.workspace_id(), Room.listing_id == listing.id)).scalar()
    my_room = broker_rooms = None
    if not is_owner:
        rooms = db.session.execute(
            access.scoped(Room).where(Room.listing_id == listing.id,
                                      or_(Room.buyer_id == member.id, Room.broker_id == member.id))
            .order_by(Room.id)).scalars().all()
        my_room = next((r for r in rooms if r.buyer_id == member.id), None)
        broker_rooms = [r for r in rooms if r.buyer_id != member.id]
    can_ask = (not is_owner and my_room is None and listing.status == "active"
               and (member.role in ("buyer", "broker") or member.is_manager))
    can_share = listing.status == "active" and (member.role == "broker" or member.is_manager)
    nearby = db.session.execute(
        browse_query({"energy_type": listing.energy_type, "region": listing.region})
        .where(Listing.id != listing.id).order_by(*_ORDER[DEFAULT_SORT]).limit(NEARBY)).scalars().all()
    return render_template(
        "brokerage/deals/detail.html", listing=listing, member=member, is_owner=is_owner, can_edit=can_edit,
        interested=interested, my_room=my_room, broker_rooms=broker_rooms or [], can_ask=can_ask,
        can_share=can_share, posted=to_local(listing.created_at), nearby=nearby)
