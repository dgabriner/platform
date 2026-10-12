"""Change tracking and change alerts (C7).

Mapper events on Property write `re_changes` rows in the same transaction as the property
write, so every path (pages, API, sheet import, /admin, seed) is covered, the way Commodities
keeps its managed alert rules in sync:

* insert: a `created` row (the first price history point), plus `area_match` for each enabled
  watch area of the workspace the new property matches (a new listing in a watch area);
* update: `price_drop` / `price_rise` when the price changes between two numbers, `status`
  when the shortlist status changes, `listing_status` when the market status changes, and
  `area_match` when the property starts to match an enabled area it did not match before
  (moved inside, or a price cut under the area's limit). Leaving an area records nothing.

Alerting kinds (models.change.ALERT_KINDS) are delivered by the `realestate_change_alerts`
job (jobs.py), the same in-app inbox as core alerts: one notification per active member of
the workspace, nothing sent outside. New watch-area matches are also rendered as an SMS-sized
text and handed to `sms.send_sms_stub`, which only logs it and returns it in the job result
(delivered False): the seam for a later Twilio channel, with no real send. Each change row is claimed once with a guarded UPDATE
(`notified_at IS NULL`), so two workers never notify the same change twice. The page, API and
import paths queue the job after their commit (`queue_change_alerts`); a change made in /admin
waits for the next run (`flask jobs enqueue realestate_change_alerts`).
"""
import contextvars
import logging
from contextlib import contextmanager
from datetime import date

from platform_app.apps.realestate.models.change import ALERT_KINDS, Change
from platform_app.apps.realestate.models.property import Property
from platform_app.apps.realestate.models.watch_area import WatchArea
from platform_app.core.extensions import db
from platform_app.core.utils import to_local, utcnow

log = logging.getLogger("platform.apps.realestate.changes")
TRACKED = ("price", "acreage", "status", "listing_status", "latitude", "longitude")
_SOURCE = contextvars.ContextVar("realestate_change_source", default=None)
_OBSERVED_ON = contextvars.ContextVar("realestate_change_observed_on", default=None)


@contextmanager
def change_context(source: str, observed_on: date | None = None):
    """Label the changes written inside the block (e.g. source="import" with the sheet date)."""
    t1, t2 = _SOURCE.set(source), _OBSERVED_ON.set(observed_on)
    try:
        yield
    finally:
        _SOURCE.reset(t1)
        _OBSERVED_ON.reset(t2)


def set_observed_on(value: date | None) -> None:
    """Set the observed date for the next writes inside a change_context (per import row)."""
    _OBSERVED_ON.set(value)


def _source() -> str:
    explicit = _SOURCE.get()
    if explicit:
        return explicit
    from flask import has_request_context, request
    if not has_request_context():
        return "app"
    path = request.path or ""
    if path.startswith("/api/"):
        return "api"
    if path.startswith("/admin"):
        return "admin"
    return "page"


def _fmt_money(v):
    return None if v is None else f"{v:.2f}"


def _row(connection, prop_id):
    t = Property.__table__
    return connection.execute(db.select(*(t.c[k] for k in ("workspace_id", *TRACKED)))
                              .where(t.c.id == prop_id)).mappings().first()


def _areas(connection, workspace_id):
    t = WatchArea.__table__
    return connection.execute(db.select(t).where(t.c.workspace_id == workspace_id,
                                                 t.c.enabled.is_(True))
                              .order_by(t.c.id)).mappings().all()


def _insert(connection, rows):
    if rows:
        connection.execute(db.insert(Change.__table__), rows)


def _local_date(now):
    from flask import current_app, has_app_context
    tz = current_app.config.get("DISPLAY_TZ", "America/Los_Angeles") if has_app_context() else "America/Los_Angeles"
    return to_local(now, tz).date()


def _base(workspace_id, prop_id, now):
    return {"workspace_id": workspace_id, "property_id": prop_id, "source": _source(),
            "observed_on": _OBSERVED_ON.get() or _local_date(now), "created_at": now,
            "old_value": None, "new_value": None, "price": None, "watch_area_id": None,
            "notified_at": None}


def _area_rows(connection, base, before, after, price):
    from platform_app.apps.realestate.geo import area_matches
    out = []
    for area in _areas(connection, base["workspace_id"]):
        if area_matches(area, after) and not (before is not None and area_matches(area, before)):
            out.append({**base, "kind": "area_match", "new_value": area["name"][:200],
                        "watch_area_id": area["id"], "price": price, "alert": True})
    return out


def _after_insert(mapper, connection, target):
    after = _row(connection, target.id)
    if after is None:
        return
    now = utcnow()
    base = _base(after["workspace_id"], target.id, now)
    rows = [{**base, "kind": "created", "new_value": after["status"], "price": after["price"],
             "alert": False}]
    rows += _area_rows(connection, base, None, dict(after), after["price"])
    _insert(connection, rows)


def _before_update(mapper, connection, target):
    """Stash the stored values; the UPDATE has not run yet."""
    before = _row(connection, target.id)
    target.__dict__["_re_before"] = dict(before) if before is not None else None


def _after_update(mapper, connection, target):
    before = target.__dict__.pop("_re_before", None)
    after = _row(connection, target.id)
    if before is None or after is None:
        return
    after = dict(after)
    now = utcnow()
    base = _base(after["workspace_id"], target.id, now)
    rows = []
    old_p, new_p = before["price"], after["price"]
    if old_p is not None and new_p is not None and old_p != new_p:
        rows.append({**base, "kind": "price_drop" if new_p < old_p else "price_rise",
                     "old_value": _fmt_money(old_p), "new_value": _fmt_money(new_p), "price": new_p,
                     "alert": new_p < old_p})
    for key in ("status", "listing_status"):
        if before[key] != after[key]:
            rows.append({**base, "kind": key, "old_value": before[key], "new_value": after[key],
                         "price": new_p, "alert": True})
    rows += _area_rows(connection, base, before, after, new_p)
    _insert(connection, rows)


db.event.listen(Property, "after_insert", _after_insert)
db.event.listen(Property, "before_update", _before_update)
db.event.listen(Property, "after_update", _after_update)


# --- alerts ---------------------------------------------------------------------------------

def pending_alerts_select(workspace_id=None):
    stmt = db.select(Change).where(Change.alert.is_(True), Change.notified_at.is_(None))
    if workspace_id is not None:
        stmt = stmt.where(Change.workspace_id == workspace_id)
    return stmt


def queue_change_alerts(trigger: str = "page"):
    """Queue the alerts job when there is anything to deliver. Never raises: a failed enqueue
    leaves the changes pending for the next run."""
    try:
        if db.session.execute(pending_alerts_select().with_only_columns(Change.id).limit(1)).first():
            from platform_app.core.jobs import enqueue
            return enqueue("realestate_change_alerts", trigger=trigger)
    except Exception:  # noqa: BLE001  (queueing must never fail the write that already committed)
        db.session.rollback()
        log.exception("could not queue realestate_change_alerts")
    return None


def _member_user_ids(workspace_id: int) -> list[int]:
    from platform_app.core.models import Membership, User
    return list(db.session.execute(
        db.select(Membership.user_id).join(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == workspace_id, User.active.is_(True))
        .order_by(Membership.user_id)).scalars())


def _money(v):
    # finite-ok: price already stored on a Float column, or a string written from one
    return "-" if v in (None, "") else f"${float(v):,.0f}"


def change_message(change: Change, prop: Property) -> tuple[str, str]:
    """(title, body) for one alerting change."""
    name = prop.name
    ppa = prop.price_per_acre
    ppa_txt = f", {_money(ppa)}/acre" if ppa is not None else ""
    if change.kind == "price_drop":
        # finite-ok: price strings written by _fmt_money from Float columns
        old, new = float(change.old_value), float(change.new_value)
        pct = (new - old) / old * 100 if old else 0.0
        return (f"Price drop: {name}",
                f"{_money(old)} to {_money(new)} ({pct:+.1f}%){ppa_txt}.")
    if change.kind == "status":
        return (f"Shortlist status: {name}", f"{change.old_value or '-'} to {change.new_value or '-'}.")
    if change.kind == "listing_status":
        return (f"Listing status: {name}", f"{change.old_value or 'unknown'} to {change.new_value or 'unknown'}.")
    if change.kind == "area_match":
        where = ", ".join(x for x in (prop.county, prop.state) if x)
        return (f"New match in {change.new_value}: {name}",
                f"{_money(prop.price)}, {prop.acreage if prop.acreage is not None else '-'} acres"
                f"{ppa_txt}{', ' + where if where else ''}.")
    return (f"Change: {name}", change.kind)


def notify_pending_changes(*, limit: int = 500, now=None) -> dict:
    """Turn pending alerting changes into inbox notifications. Each change is claimed with
    `UPDATE ... WHERE notified_at IS NULL` and committed with its notifications, so a change is
    delivered once even with two workers. Returns counts."""
    from platform_app.core.models import Notification
    now = now or utcnow()
    ids = db.session.execute(pending_alerts_select().with_only_columns(Change.id)
                             .order_by(Change.id).limit(limit)).scalars().all()
    from platform_app.apps.realestate.sms import send_sms_stub, sms_text
    out = {"pending": len(ids), "delivered": 0, "notifications": 0, "skipped": 0, "sms_stub": []}
    for cid in ids:
        claimed = db.session.execute(db.update(Change).where(
            Change.id == cid, Change.notified_at.is_(None)).values(notified_at=now)).rowcount
        if claimed != 1:
            db.session.rollback()
            out["skipped"] += 1
            continue
        change = db.session.get(Change, cid)
        prop = db.session.get(Property, change.property_id)
        if change.kind not in ALERT_KINDS or prop is None:
            db.session.commit()
            out["skipped"] += 1
            continue
        title, body = change_message(change, prop)
        for uid in _member_user_ids(change.workspace_id):
            db.session.add(Notification(workspace_id=change.workspace_id, user_id=uid, kind="realestate",
                                        title=title[:200], body=body, url=f"/realestate/{prop.id}",
                                        created_at=now))
            out["notifications"] += 1
        db.session.commit()
        out["delivered"] += 1
        if change.kind == "area_match":   # new-match alerts also go to the SMS stub (never sent)
            out["sms_stub"].append(send_sms_stub(sms_text(title, body), change_id=change.id))
    log.info("realestate change alerts", extra=out)
    return out
