"""Commodities refresh hook for `flask data schedule-catalog`.

Schedules the real series that real watchlist rows (the starter watchlist, or rows a member
added) point at. Demo rows, named "... (fake)" or linked to a fake series, are skipped, so the
real path never schedules or shows example numbers as if they were real.
"""
from __future__ import annotations

from platform_app.core.extensions import db

FAKE_MARK = "(fake)"


def is_fake_row(commodity, series) -> bool:
    return FAKE_MARK in (commodity.name or "").lower() or series is None or series.source == "fake" \
        or bool((series.meta or {}).get("example"))


def schedule_catalog(*, every_seconds: int, resume: bool, network_on: bool, pause: bool = False) -> dict:
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.core.connectors import get_connector
    from platform_app.core.data.catalog_schedules import ensure_series_schedule
    from platform_app.core.models import Series

    lines, seen = [], set()
    rows = db.session.execute(db.select(Commodity).order_by(Commodity.id)).scalars().all()
    for c in rows:
        series = db.session.get(Series, c.series_id) if c.series_id else None
        if is_fake_row(c, series) or series.id in seen:
            continue
        seen.add(series.id)
        try:
            configured = get_connector(series.source).is_configured()
        except Exception:  # noqa: BLE001 - unknown source: leave it for an operator
            configured = False
        if not configured and not pause:
            lines.append(f"commodities {series.key} skipped: {series.source} not configured")
            continue
        action = ensure_series_schedule(series, every_seconds, resume=resume, net=network_on, pause=pause)
        lines.append(f"commodities {series.key} {action}")
    db.session.flush()
    return {"lines": lines}
