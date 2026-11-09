"""Enable daily refresh schedules for the source catalog: `flask data schedule-catalog`.

Walks ``sources_refresh.CATALOG``. A keyless source (bls, pinksheet) always gets a
schedule; a keyed source only when its key is set. Enabled apps may add their own rows
through a ``refresh.schedule_catalog(every_seconds, resume, network_on)`` hook (World Data
feeds, Commodities watchlist series). Core does not import those apps.

Idempotent: a rerun creates no new series or schedules. An existing schedule keeps its
interval. A paused schedule stays paused unless ``resume`` is passed.

Network off (``CONNECTOR_ALLOW_NETWORK`` false, the default): new schedules are created
paused, so the jobs tick never tries a fetch that is bound to fail. Rerun with network on
and ``--resume`` to turn them on. ``--pause`` turns catalog schedules and real feeds off
and creates nothing. Never fetches. A new schedule's first run is one
interval out; run ``flask data refresh-sources`` once for the first pull.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from flask import current_app

from platform_app.core.extensions import db
from platform_app.core.registry import collect, enabled_names
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.data")

# A schedule shorter than this would poll monthly World Bank and BLS files far too often.
MIN_CATALOG_INTERVAL_SECONDS = 6 * 3600


def network_on() -> bool:
    return bool(current_app.config.get("CONNECTOR_ALLOW_NETWORK", False))


def ensure_series_schedule(series, every_seconds: int, *, resume: bool, net: bool,
                           pause: bool = False) -> str:
    """Give ``series`` a schedule if it has none. Returns created, created_paused, resumed,
    paused (left as is), paused_now, absent or unchanged. Does not commit.

    ``pause`` only turns existing schedules off and creates nothing. Resuming a schedule whose
    next run is already past moves it to one interval from now, so a long paused series is
    not refreshed (with the full history window) the moment it is turned back on."""
    from platform_app.core.data.schedules import set_schedule

    sched = series.schedule
    if pause:
        if sched is None:
            return "absent"
        if sched.enabled:
            sched.enabled = False
            return "paused_now"
        return "paused"
    if sched is None:
        sched = set_schedule(series, every_seconds, enabled=net, commit=False)
        # First run one interval out, not at once: `flask data refresh-sources` does the first
        # pull with the catalog's short history window. A tick refresh of an empty series would
        # page the full history and can spend a whole day of BLS v1 budget (25 requests).
        sched.next_run_at = utcnow() + timedelta(seconds=every_seconds)
        return "created" if net else "created_paused"
    if sched.enabled:
        return "unchanged"
    if resume and net:
        sched.enabled = True
        now = utcnow()
        if sched.next_run_at is None or sched.next_run_at < now:
            sched.next_run_at = now + timedelta(seconds=sched.interval_seconds or every_seconds)
        return "resumed"
    return "paused"


def _series_for(source: str, external_id: str):
    from platform_app.core.data.refresh import add_series
    from platform_app.core.models import Series

    series = db.session.execute(
        db.select(Series).filter_by(source=source, external_id=external_id)).scalar()
    if series is None:
        series, _created, _note = add_series(source, external_id, fetch_metadata=False)
    return series


def schedule_catalog(every: str | int = "1d", *, resume: bool = False, pause: bool = False) -> dict:
    """Ensure catalog schedules. Returns {"rows": [...], "hooks": [...], "lines": [...]}."""
    from platform_app.core.data.schedules import parse_interval
    from platform_app.core.data.sources_refresh import CATALOG, _configured

    if pause and resume:
        raise ValueError("pass --pause or --resume, not both")
    seconds = parse_interval(every)
    if seconds < MIN_CATALOG_INTERVAL_SECONDS:
        raise ValueError(f"catalog interval must be at least {MIN_CATALOG_INTERVAL_SECONDS // 3600}h")
    net = network_on()
    rows = []
    for spec in CATALOG:
        key = f"{spec.source}:{spec.external_id}"
        ok, reason = _configured(spec.source)
        if not ok and not pause:
            rows.append({"key": key, "action": "skipped", "reason": reason})
            continue
        if pause:
            from platform_app.core.models import Series
            series = db.session.execute(
                db.select(Series).filter_by(source=spec.source, external_id=spec.external_id)).scalar()
            rows.append({"key": key, "action": "absent" if series is None else
                         ensure_series_schedule(series, seconds, resume=False, net=net, pause=True)})
            continue
        series = _series_for(spec.source, spec.external_id)
        if spec.label and (series.title or "") in ("", series.external_id):
            series.title = spec.label[:500]
        rows.append({"key": key, "action": ensure_series_schedule(series, seconds, resume=resume, net=net)})
    db.session.commit()

    hooks = []
    for fn in collect("refresh", "schedule_catalog", enabled_names()):
        try:
            hooks.append(fn(every_seconds=seconds, resume=resume, network_on=net, pause=pause))
            db.session.commit()
        except Exception as exc:  # noqa: BLE001 - one app hook must not stop the others
            db.session.rollback()
            log.warning("schedule_catalog hook failed", extra={"error": type(exc).__name__})
            hooks.append({"hook": getattr(fn, "__module__", "?"), "error": type(exc).__name__})

    lines = [f"{r['key']} {r['action']}" + (f": {r['reason']}" if r.get("reason") else "") for r in rows]
    for note in hooks:
        lines.extend(note.get("lines", []))
        if note.get("error"):
            lines.append(f"hook failed: {note['hook']} ({note['error']})")
    if not net and not pause:
        lines.append("network off (CONNECTOR_ALLOW_NETWORK=false): new schedules and feeds are paused; "
                     "set it to true and rerun with --resume")
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["action"]] = counts.get(r["action"], 0) + 1
    lines.append("schedule-catalog: " + ", ".join(f"{v} {k}" for k, v in sorted(counts.items())))
    return {"rows": rows, "hooks": hooks, "lines": lines, "network_on": net}
