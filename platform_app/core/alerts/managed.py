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
from platform_app.core.utils import utcnow


def _table():
    from platform_app.core.models import AlertRule
    return AlertRule.__table__


def sync_managed_rule(connection, *, managed_by: str, managed_ref: str, workspace_id: int,
                      series_id: int | None, kind: str, threshold: float | None, name: str = "") -> str:
    """Create, update or delete the rule `managed_ref` so it matches the app row. A missing
    series or threshold deletes it (its events and notifications go with it). Returns
    "created", "updated", "deleted" or "unchanged". A changed series or threshold re-arms it;
    `enabled` is left as the user set it."""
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
    if row is None:
        connection.execute(t.insert().values(
            workspace_id=workspace_id, name=name, series_id=series_id, kind=kind, threshold=float(threshold),
            window_days=None, enabled=True, armed=True, managed_by=managed_by, managed_ref=managed_ref,
            created_at=now))
        return "created"
    want = {"workspace_id": workspace_id, "series_id": series_id, "kind": kind,
            "threshold": float(threshold), "name": name}
    if all(getattr(row, k) == v for k, v in want.items()):
        return "unchanged"
    values = dict(want, updated_at=now)
    if row.series_id != series_id or row.threshold != float(threshold) or row.kind != kind:
        values["armed"] = True
    connection.execute(t.update().where(t.c.id == row.id).values(**values))
    return "updated"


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
