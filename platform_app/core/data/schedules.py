"""Refresh schedules: a series_schedules row per series ("every 6h"). The scheduler calls
enqueue_due() every DATA_SCHEDULE_SECONDS; each due row is claimed atomically (UPDATE ...
WHERE next_run_at = <old value>) and turned into one refresh_series job with a dedupe key,
so several schedulers (web workers + `flask worker`) never enqueue the same run twice.
The next run is counted from now, so a stopped worker does not cause a burst of catch-up runs.
"""
import logging
import re
from datetime import timedelta

from sqlalchemy import update

from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.data")
MIN_INTERVAL = 60
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}


def parse_interval(value) -> int:
    """'30m', '6h', '1d', '2w', '3600s' or a number of seconds -> seconds (at least 60)."""
    if isinstance(value, int):
        seconds = value
    else:
        m = re.fullmatch(r"\s*(\d+)\s*([smhdw]?)\s*", str(value or "").lower())
        if not m:
            raise ValueError(f"Bad interval {value!r}; use e.g. 30m, 6h, 1d, 1w")
        seconds = int(m.group(1)) * _UNITS[m.group(2) or "s"]
    if seconds < MIN_INTERVAL:
        raise ValueError(f"Interval must be at least {MIN_INTERVAL} seconds")
    return seconds


def format_interval(seconds: int) -> str:
    for unit in ("w", "d", "h", "m"):
        if seconds % _UNITS[unit] == 0:
            return f"{seconds // _UNITS[unit]}{unit}"
    return f"{seconds}s"


def set_schedule(series, every, *, enabled: bool = True, commit: bool = True):
    """Create or update the series' schedule. A new schedule is due at once."""
    from platform_app.core.models import SeriesSchedule
    seconds = parse_interval(every)
    sched = series.schedule
    if sched is None:
        sched = SeriesSchedule(series=series, interval_seconds=seconds, enabled=enabled, next_run_at=utcnow())
        db.session.add(sched)
    else:
        if sched.interval_seconds != seconds:
            sched.next_run_at = min(sched.next_run_at, utcnow() + timedelta(seconds=seconds))
        sched.interval_seconds, sched.enabled = seconds, enabled
    if commit:
        db.session.commit()
    return sched


def enqueue_due(now=None, limit: int = 100) -> list:
    """Enqueue refresh_series for every enabled schedule that is due; returns the jobs."""
    from platform_app.core.jobs import enqueue
    from platform_app.core.models import SeriesSchedule
    now = now or utcnow()
    due = db.session.execute(
        db.select(SeriesSchedule.id, SeriesSchedule.series_id, SeriesSchedule.next_run_at,
                  SeriesSchedule.interval_seconds)
        .where(SeriesSchedule.enabled.is_(True), SeriesSchedule.next_run_at <= now)
        .order_by(SeriesSchedule.next_run_at).limit(limit)).all()
    jobs = []
    for sched_id, series_id, old_next, interval in due:
        res = db.session.execute(
            update(SeriesSchedule).where(SeriesSchedule.id == sched_id, SeriesSchedule.next_run_at == old_next)
            .values(next_run_at=now + timedelta(seconds=interval), last_enqueued_at=now))
        db.session.commit()
        if res.rowcount != 1:
            continue  # another scheduler claimed it
        jobs.append(enqueue("refresh_series", series_id=series_id, trigger="schedule",
                            dedupe_key=f"refresh_series:{series_id}:{old_next.isoformat()}"))
    if jobs:
        log.info("scheduled refreshes enqueued", extra={"count": len(jobs)})
    return jobs
