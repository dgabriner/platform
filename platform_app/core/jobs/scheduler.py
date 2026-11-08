"""Scheduling: in-process/blocking APScheduler that polls the queue, enqueues due series
refreshes (series_schedules) and runs the nightly digest."""
import logging
import traceback
from datetime import datetime

from flask import current_app

from platform_app.core.extensions import db
from platform_app.core.jobs.queue import enqueue, run_pending

log = logging.getLogger("platform.jobs")


def schedule_nightly(today: str | None = None):
    """Enqueue tonight's digest exactly once, even if several schedulers fire.

    ``today`` is the local date (ISO) in DISPLAY_TZ; default: now."""
    from zoneinfo import ZoneInfo
    today = today or datetime.now(ZoneInfo(current_app.config["DISPLAY_TZ"])).date().isoformat()
    return enqueue("nightly_digest", dedupe_key=f"nightly_digest:{today}")


def _nightly_state(key: str, enqueue_fn) -> str:
    """'queued' when this call created the job, 'exists' when the dedupe key already had one."""
    from platform_app.core.models import Job
    if db.session.execute(db.select(Job.id).filter_by(dedupe_key=key)).first() is not None:
        return "exists"
    job = enqueue_fn()  # a tick racing this one may win the insert; enqueue() then dedupes
    return "exists" if getattr(job, "deduplicated", False) else "queued"


def tick(now: datetime | None = None) -> dict:
    """One cron pass of what the scheduler does (for hosts with no ``flask worker``).

    1. enqueue_due() for due series schedules.
    2. Once the local hour in DISPLAY_TZ is at or after NIGHTLY_HOUR, the nightly digest
       (key ``nightly_digest:<local date>``) and the daily alert check, both deduped per day.
    3. Enabled apps' ``refresh.tick`` hooks (enqueue only, deduped).
    4. run_pending().
    A step that raises is logged and rolled back, the later steps still run, and its name is
    listed in ``errors``. ``now`` is an aware datetime or naive UTC (tests pass one)."""
    from datetime import timezone
    from zoneinfo import ZoneInfo

    from platform_app.core.alerts.evaluator import enqueue_daily_alerts
    from platform_app.core.data.schedules import enqueue_due

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now_utc = now.astimezone(timezone.utc).replace(tzinfo=None)
    local = now.astimezone(ZoneInfo(current_app.config["DISPLAY_TZ"]))
    today = local.date().isoformat()
    out = {"refreshes": 0, "nightly": "not_due", "alerts": "not_due", "ran": 0, "errors": []}

    def step(name, fn):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001  (one bad step must not stop the others)
            log.exception("jobs tick step failed", extra={"step": name})
            db.session.rollback()
            out["errors"].append(name)
            out.setdefault("error_types", {})[name] = type(exc).__name__
            # for the CLI's stderr (app log records go to stdout, so to jobs.log under cron)
            out.setdefault("tracebacks", {})[name] = traceback.format_exc()
            return None

    jobs = step("schedules", lambda: enqueue_due(now=now_utc))
    out["refreshes"] = len(jobs or [])
    if local.hour >= current_app.config["NIGHTLY_HOUR"]:
        out["nightly"] = step("nightly", lambda: _nightly_state(
            f"nightly_digest:{today}", lambda: schedule_nightly(today))) or "error"
        out["alerts"] = step("alerts", lambda: _nightly_state(
            f"evaluate_alerts:nightly:{today}", lambda: enqueue_daily_alerts(today))) or "error"
    out["apps"] = step("apps", lambda: _app_ticks(now_utc, out)) or []
    out["ran"] = step("run", run_pending) or 0
    return out


def _app_ticks(now_utc: datetime, out: dict) -> list:
    """Run each enabled app's ``refresh.tick(now)`` hook (for example World Data feed polls).

    A hook only enqueues (deduped); the jobs run in the same tick's run_pending(). Each hook
    has its own try: one that raises is rolled back and listed in ``out["errors"]`` as
    ``apps:<app>``, and the other hooks still run. Rollback also discards earlier hooks' uncommitted work."""
    from platform_app.core.registry import enabled_names, import_submodules
    notes = []
    for name in enabled_names():
        for mod in import_submodules(name, "refresh"):
            fn = getattr(mod, "tick", None)
            if fn is None:
                continue
            try:
                notes.append(fn(now=now_utc))
            except Exception as exc:  # noqa: BLE001 - one app must not stop the others
                log.exception("jobs tick app hook failed", extra={"app": name})
                db.session.rollback()
                out["errors"].append(f"apps:{name}")
                out.setdefault("error_types", {})[f"apps:{name}"] = type(exc).__name__
                out.setdefault("tracebacks", {})[f"apps:{name}"] = traceback.format_exc()
    return notes


def build_scheduler(app, blocking: bool = False):
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.schedulers.blocking import BlockingScheduler

    cls = BlockingScheduler if blocking else BackgroundScheduler
    sched = cls(timezone=app.config["DISPLAY_TZ"], job_defaults={"coalesce": True, "max_instances": 1})

    def poll():
        with app.app_context():
            try:
                run_pending()
            finally:
                db.session.remove()

    def nightly():
        with app.app_context():
            try:
                schedule_nightly()
                from platform_app.core.alerts.evaluator import enqueue_daily_alerts
                enqueue_daily_alerts()
                run_pending()
            finally:
                db.session.remove()

    def data_schedules():
        with app.app_context():
            try:
                from platform_app.core.data.schedules import enqueue_due
                enqueue_due()
            except Exception:  # noqa: BLE001  (never kill the scheduler thread)
                log.exception("data schedule tick failed")
                db.session.rollback()
            finally:
                db.session.remove()

    sched.add_job(poll, "interval", seconds=app.config["JOB_POLL_SECONDS"], id="poll-queue")
    sched.add_job(data_schedules, "interval", seconds=app.config["DATA_SCHEDULE_SECONDS"], id="data-schedules")
    sched.add_job(nightly, "cron", hour=app.config["NIGHTLY_HOUR"], minute=0, id="nightly-digest")
    return sched


def init_jobs(app):
    from platform_app.core import registry
    from platform_app.core.jobs import tasks  # noqa: F401  (register core task functions)
    from platform_app.core.data import tasks as data_tasks  # noqa: F401  (refresh_series, ...)
    from platform_app.core.alerts import tasks as alert_tasks  # noqa: F401  (evaluate_alerts)
    for name in registry.enabled_names(app):
        registry.import_submodules(name, "jobs")  # register enabled apps' tasks

    if not app.config.get("SCHEDULER_ENABLED") or app.testing:
        return
    import threading
    lock = threading.Lock()

    # Started lazily on the first request so CLI commands (migrations, generator...) never
    # spin up a scheduler; each web worker process gets its own poller (claims are atomic).
    @app.before_request
    def _start_scheduler_once():
        if "scheduler" in app.extensions:
            return
        with lock:
            if "scheduler" in app.extensions:
                return
            sched = build_scheduler(app)
            sched.start()
            app.extensions["scheduler"] = sched
            log.info("in-process scheduler started",
                     extra={"poll_seconds": app.config["JOB_POLL_SECONDS"],
                            "nightly_hour": app.config["NIGHTLY_HOUR"]})
