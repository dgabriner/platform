"""Rules an app keeps in sync with its own rows ("managed" rules).

An app that has its own threshold columns (Commodities Tracker: alert_above / alert_below)
stores them as core alert rules too, so the evaluator, events and inbox work the same for
every app. Each managed rule has `managed_by` (the app name) and a unique `managed_ref`
(for example "cmd_commodities:12:above"). The app calls sync_managed_rule() from its mapper
events (same connection and transaction as its own row), so pages, the API and /admin all
stay in sync. Managed rules are read-only on the core pages and API except `enabled`.

These helpers use the Core table on a Connection on purpose: they run inside flush events,
where adding ORM objects to the session is not allowed.
"""
from sqlalchemy import select

from platform_app.core.extensions import db
from platform_app.core.numbers import parse_finite
from platform_app.core.utils import utcnow


def _table():
    from platform_app.core.models import AlertRule
    return AlertRule.__table__


def sync_managed_rule(connection, *, managed_by: str, managed_ref: str, workspace_id: int,
                      series_id: int | None, kind: str, threshold: float | None, name: str = "") -> str:
    """Create, update or delete the rule `managed_ref` so it matches the app row. A missing
    series or threshold deletes it (its events and notifications go with it). Returns
    "created", "updated", "deleted" or "unchanged". A new rule, and a rule whose series, kind
    or threshold changes, starts armed only when its condition does not already hold
    (initial_armed), so neither creating nor editing fires for a value that is already past
    the threshold. A name-only change leaves `armed` alone; `enabled` is left as the user set it."""
    t = _table()
    row = connection.execute(select(t.c.id, t.c.workspace_id, t.c.series_id, t.c.kind, t.c.threshold, t.c.name)
                             .where(t.c.managed_ref == managed_ref)).first()
    if series_id is None or threshold is None:
        if row is None:
            return "unchanged"
        connection.execute(t.delete().where(t.c.id == row.id))
        return "deleted"
    name = (name or "")[:200]
    now = utcnow()
    threshold = parse_finite(threshold, field="threshold")
    if row is None:
        connection.execute(t.insert().values(
            workspace_id=workspace_id, name=name, series_id=series_id, kind=kind, threshold=threshold,
            window_days=None, enabled=True, managed_by=managed_by, managed_ref=managed_ref, created_at=now,
            armed=initial_armed(connection, series_id, kind, threshold)))
        return "created"
    want = {"workspace_id": workspace_id, "series_id": series_id, "kind": kind,
            "threshold": threshold, "name": name}
    if all(getattr(row, k) == v for k, v in want.items()):
        return "unchanged"
    values = dict(want, updated_at=now)
    if row.series_id != series_id or row.threshold != threshold or row.kind != kind:
        # a changed condition starts over exactly like a new rule: disarmed when it already holds
        values["armed"] = initial_armed(connection, series_id, kind, threshold)
    connection.execute(t.update().where(t.c.id == row.id).values(**values))
    return "updated"


def initial_armed(connection, series_id: int, kind: str, threshold: float, window_days: int | None = None) -> bool:
    """Armed state for a rule that starts now: False when its condition already holds on the
    series' latest observation, so a threshold that was crossed before the rule existed does
    not fire on the first evaluation (it fires after the value clears and crosses again).
    True when the condition does not hold or cannot be checked (no data, no percent base).
    Uses `connection` so it works inside flush events and migrations."""
    from datetime import timedelta

    from platform_app.core.alerts.rules import condition_met
    from platform_app.core.models import Observation
    obs = Observation.__table__

    def point(before=None):
        stmt = select(obs.c.date, obs.c.value).where(obs.c.series_id == series_id)
        if before is not None:
            stmt = stmt.where(obs.c.date <= before)
        return connection.execute(stmt.order_by(obs.c.date.desc()).limit(1)).first()

    latest = point()
    if latest is None:
        return True
    base = None
    if kind in ("pct_up", "pct_down"):
        b = point(latest.date - timedelta(days=window_days or 0))
        base = float(b.value) if b is not None else None  # finite-ok: observation column stored finite
    return condition_met(kind, threshold, float(latest.value), base) is not True  # finite-ok: observation column stored finite


def delete_managed_rules(connection, managed_refs) -> int:
    t = _table()
    refs = list(managed_refs)
    if not refs:
        return 0
    return connection.execute(t.delete().where(t.c.managed_ref.in_(refs))).rowcount


def managed_rules(managed_by: str, workspace_id: int | None) -> dict:
    """managed_ref -> AlertRule for one app in one workspace (ORM objects, for display)."""
    from platform_app.core.models import AlertRule
    if workspace_id is None:
        return {}
    rows = db.session.execute(db.select(AlertRule).where(
        AlertRule.managed_by == managed_by, AlertRule.workspace_id == workspace_id)).scalars()
    return {r.managed_ref: r for r in rows}
