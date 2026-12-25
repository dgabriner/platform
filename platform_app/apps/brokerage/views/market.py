"""Market at a glance: KPIs, the deal board, price bands, volume by start quarter, the pipeline,
recent activity and sourced reference prices. The home page shows a compact version.

    /brokerage/market   every section below, for any active member

Every figure counts the brokerage workspace only, sample listings included (the page says how many
of the active deals are samples). Nothing here names a member: activity lines use deal refs, energy
types, regions and sizes, and the pipeline only counts rooms. A handful of grouped queries feed the
page; medians come from the price list in Python. Bars are plain divs with width percentages.
"""
from __future__ import annotations

import datetime as dt
import statistics

from flask import render_template
from sqlalchemy import and_, case, func

from platform_app.apps.brokerage import access, samples
from platform_app.apps.brokerage.access import member_required
from platform_app.apps.brokerage.constants import ENERGY_TYPES, REGIONS, ROOM_STAGES, UNITS, label
from platform_app.apps.brokerage.models.listing import Listing
from platform_app.apps.brokerage.models.market import MarketRef
from platform_app.apps.brokerage.models.room import Room
from platform_app.apps.brokerage.views import bp
from platform_app.core.extensions import db
from platform_app.core.utils import to_local, utcnow

NEW_DAYS = 7
QUARTERS = 8
ACTIVITY_MAX = 10
STRIP_MAX = 6
CLOSED_ROOM_STAGES = ("closed", "declined")
SHOWN_STATUSES = ("active", "under_contract", "closed")  # listings that were public at some point
CONFIDENCE_PILL = {"high": "ok", "medium": "", "low": "warn"}


# --- small helpers -------------------------------------------------------------------------------
def _qty(value) -> str:
    return f"{value:,.0f}" if value == int(value) else f"{value:,.2f}"


def _ordered(choices, present) -> list[tuple[str, str]]:
    """(value, label) for each value in `present`, in the choice list's order; unknown values last."""
    known = [(v, text) for v, text in choices if v in present]
    extra = sorted(v for v in present if v not in {v for v, _ in choices})
    return known + [(v, v) for v in extra]


def _width(n, top) -> int:
    """Bar width in percent of the biggest bar; a non-zero bar is never thinner than 2 percent."""
    if not n or not top:
        return 0
    return max(2, round(100 * n / top))


def _quarter_start(day: dt.date) -> dt.date:
    return dt.date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)


def _add_months(day: dt.date, months: int) -> dt.date:
    y, m = divmod(day.month - 1 + months, 12)
    return dt.date(day.year + y, m + 1, 1)


def unit_suffix(unit: str) -> str:
    """"$/MWh" -> "/MWh" (shown right after a $ figure); any other unit gets a leading space."""
    unit = unit or ""
    if unit.startswith("$/"):
        return unit[1:]
    return f" {unit}" if unit else ""


# --- figures -------------------------------------------------------------------------------------
def overview(ws_id, now=None) -> dict:
    """The KPI tiles: active deals, listed notional of active deals with a known total (and how
    many have one), active sample deals, deals posted in the last week and open deal rooms."""
    now = now or utcnow()
    active = Listing.status == "active"
    priced = and_(active, Listing.total_value.is_not(None))
    row = db.session.execute(db.select(
        func.sum(case((active, 1), else_=0)),
        func.sum(case((priced, Listing.total_value), else_=0.0)),
        func.sum(case((priced, 1), else_=0)),
        func.sum(case((and_(active, Listing.is_sample.is_(True)), 1), else_=0)),
        func.sum(case((and_(Listing.created_at >= now - dt.timedelta(days=NEW_DAYS),
                            Listing.status.in_(SHOWN_STATUSES)), 1), else_=0)),
    ).where(*samples.listing_where(ws_id))).one()
    open_rooms = db.session.execute(
        db.select(func.count(Room.id))
        .where(*samples.room_where(ws_id), Room.stage.not_in(CLOSED_ROOM_STAGES))).scalar()
    return dict(active=int(row[0] or 0), notional=row[1] or 0, priced=int(row[2] or 0), samples=int(row[3] or 0),
                new_week=int(row[4] or 0), open_rooms=int(open_rooms or 0))


def active_counts(ws_id) -> dict[tuple[str, str], int]:
    """{(region, energy_type): active deals}."""
    rows = db.session.execute(
        db.select(Listing.region, Listing.energy_type, func.count(Listing.id))
        .where(*samples.listing_where(ws_id), Listing.status == "active")
        .group_by(Listing.region, Listing.energy_type)).all()
    return {(r, e): int(n) for r, e, n in rows}


def energy_bars(counts: dict) -> list[dict]:
    """Active deals per energy type with their share, biggest first (the page links each to the list)."""
    per_type: dict[str, int] = {}
    for (_region, etype), n in counts.items():
        per_type[etype] = per_type.get(etype, 0) + n
    total = sum(per_type.values())
    top = max(per_type.values(), default=0)
    bars = [dict(value=v, label=text, n=per_type[v], share=round(100 * per_type[v] / total) if total else 0,
                 width=_width(per_type[v], top))
            for v, text in _ordered(ENERGY_TYPES, per_type)]
    return sorted(bars, key=lambda b: -b["n"])


def deal_board(counts: dict) -> dict:
    """Region rows x energy type columns of active deal counts, only rows and columns with deals.
    Each cell carries its region and energy type; the page links non-empty cells to the filtered list."""
    regions = _ordered(REGIONS, {r for r, _ in counts})
    types = _ordered(ENERGY_TYPES, {e for _, e in counts})
    rows = []
    for r, r_label in regions:
        cells = []
        for e, _ in types:
            n = counts.get((r, e), 0)
            cells.append(dict(n=n, region=r, energy=e, title=f"{n} {label(ENERGY_TYPES, e, None)} in {r}"))
        rows.append(dict(value=r, label=r_label, cells=cells, total=sum(c["n"] for c in cells)))
    totals = [sum(counts.get((r, e), 0) for r, _ in regions) for e, _ in types]
    return dict(rows=rows, types=types, totals=totals, total=sum(totals))


def price_bands(ws_id) -> list[dict]:
    """Per (energy type, unit) of active priced deals: count, min, median, max (None under 2 prices)."""
    rows = db.session.execute(
        db.select(Listing.energy_type, Listing.quantity_unit, Listing.price)
        .where(*samples.listing_where(ws_id), Listing.status == "active", Listing.price.is_not(None))
        .order_by(Listing.price)).all()
    groups: dict[tuple[str, str], list[float]] = {}
    for etype, unit, price in rows:
        groups.setdefault((etype, unit), []).append(price)
    type_order = [v for v, _ in _ordered(ENERGY_TYPES, {e for e, _ in groups})]
    unit_order = [v for v, _ in _ordered(UNITS, {u for _, u in groups})]
    bands = []
    for etype in type_order:
        for unit in unit_order:
            prices = groups.get((etype, unit))
            if not prices:
                continue
            enough = len(prices) >= 2
            bands.append(dict(energy=label(ENERGY_TYPES, etype, None), unit=unit, n=len(prices),
                              low=prices[0] if enough else None, high=prices[-1] if enough else None,
                              median=statistics.median(prices) if enough else None))
    return bands


def by_quarter(ws_id, today=None) -> list[dict]:
    """Active deals by start quarter for this quarter and the next seven: count and quantity per unit."""
    q0 = _quarter_start(today or utcnow().date())
    starts = [_add_months(q0, 3 * i) for i in range(QUARTERS)]
    end = _add_months(q0, 3 * QUARTERS)
    rows = db.session.execute(
        db.select(Listing.start_date, Listing.quantity_unit, func.count(Listing.id), func.sum(Listing.quantity))
        .where(*samples.listing_where(ws_id), Listing.status == "active", Listing.start_date >= q0,
               Listing.start_date < end)
        .group_by(Listing.start_date, Listing.quantity_unit)).all()
    buckets = [dict(label=f"Q{(s.month - 1) // 3 + 1} {s.year}", n=0, qty={}) for s in starts]
    for start, unit, n, qty in rows:
        i = ((start.year - q0.year) * 12 + start.month - q0.month) // 3
        if 0 <= i < QUARTERS:
            buckets[i]["n"] += int(n)
            buckets[i]["qty"][unit] = buckets[i]["qty"].get(unit, 0) + (qty or 0)
    top = max(b["n"] for b in buckets)
    for b in buckets:
        b["width"] = _width(b["n"], top)
        b["amounts"] = [f"{_qty(b['qty'][u])} {u}" for u, _ in _ordered(UNITS, set(b["qty"]))]
    return buckets


def pipeline(ws_id) -> list[dict]:
    """Deal rooms per stage across the workspace (counts only, nobody named)."""
    rows = dict(db.session.execute(
        db.select(Room.stage, func.count(Room.id)).where(*samples.room_where(ws_id)).group_by(Room.stage)).all())
    top = max(rows.values(), default=0)
    return [dict(value=v, label=text, n=int(rows.get(v, 0)), width=_width(rows.get(v, 0), top))
            for v, text in _ordered(ROOM_STAGES, set(rows) | {v for v, _ in ROOM_STAGES})]


def activity(ws_id, limit=ACTIVITY_MAX) -> list[dict]:
    """The latest events: deals posted, deals moving to contract or closing (listing status or a
    room's stage). Text names deals by ref, type, region and size only, never a member. `ref` is set
    when the deal is still active, so the page can link it."""
    events = []
    posted = db.session.execute(
        db.select(Listing.ref, Listing.energy_type, Listing.region, Listing.quantity, Listing.quantity_unit,
                  Listing.status, Listing.created_at)
        .where(*samples.listing_where(ws_id), Listing.status.in_(SHOWN_STATUSES))
        .order_by(Listing.created_at.desc(), Listing.id.desc()).limit(limit)).all()
    for ref, etype, region, qty, unit, status, at in posted:
        events.append(dict(at=at, kind="new", ref=ref if status == "active" else None,
                           text=f"New {label(ENERGY_TYPES, etype, None)} deal in {region}: {_qty(qty)} {unit}"))
    moved_at = func.coalesce(Listing.updated_at, Listing.created_at)
    moved = db.session.execute(
        db.select(Listing.ref, Listing.status, moved_at)
        .where(*samples.listing_where(ws_id), Listing.status.in_(("under_contract", "closed")))
        .order_by(moved_at.desc(), Listing.id.desc()).limit(limit)).all()
    room_at = func.coalesce(Room.updated_at, Room.created_at)
    rooms = db.session.execute(
        db.select(Listing.ref, Room.stage, room_at).select_from(Room).join(Listing, Listing.id == Room.listing_id)
        .where(*samples.room_where(ws_id), Room.stage.in_(("contract", "closed")))
        .order_by(room_at.desc(), Room.id.desc()).limit(limit)).all()
    seen: dict[str, dict] = {}
    for ref, state, at in list(moved) + list(rooms):
        text = f"{ref} closed" if state == "closed" else f"{ref} moved to contract"
        if text not in seen or at > seen[text]["at"]:
            seen[text] = dict(at=at, kind=state, ref=None, text=text)
    events.extend(seen.values())
    events.sort(key=lambda e: e["at"], reverse=True)
    for e in events:
        e["local"] = to_local(e["at"])
    return events[:limit]


def references(ws_id) -> list[MarketRef]:
    return list(db.session.execute(
        db.select(MarketRef).where(*samples.apply_ref_where(ws_id))
        .order_by(MarketRef.sort_order, MarketRef.id)).scalars())


def ref_view(ref: MarketRef) -> dict:
    url = ref.url or ""
    return dict(ref=ref, unit=unit_suffix(ref.unit), url=url if url.startswith(("https://", "http://")) else None,
                pill=CONFIDENCE_PILL.get(ref.confidence, ""))


def reference_groups(refs) -> list[dict]:
    """Every reference figure grouped by energy type. `refs` come in sort order, so groups appear in
    the order of their first figure and keep their figures in sort order."""
    groups: dict[str, list] = {}
    for r in refs:
        groups.setdefault(r.energy_type, []).append(ref_view(r))
    return [dict(label=label(ENERGY_TYPES, v, None), refs=views) for v, views in groups.items()]


def reference_strip(refs, limit=STRIP_MAX) -> list[dict]:
    """Up to `limit` figures for the home strip: the first of each energy type by sort order, then
    the next ones in order, shown in sort order."""
    picked, kinds = [], set()
    for r in refs:
        if r.energy_type not in kinds and len(picked) < limit:
            picked.append(r)
            kinds.add(r.energy_type)
    for r in refs:
        if len(picked) >= limit:
            break
        if r not in picked:
            picked.append(r)
    picked.sort(key=lambda r: (r.sort_order, r.id))
    return [ref_view(r) for r in picked]


# --- page ----------------------------------------------------------------------------------------
@bp.get("/market")
@member_required
def market():
    ws_id = access.workspace_id()
    counts = active_counts(ws_id)
    return render_template(
        "brokerage/market/market.html", kpi=overview(ws_id), energy=energy_bars(counts), board=deal_board(counts),
        bands=price_bands(ws_id), quarters=by_quarter(ws_id), stages=pipeline(ws_id), events=activity(ws_id),
        ref_groups=reference_groups(references(ws_id)))
