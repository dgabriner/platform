"""Scheduling: in-process/blocking APScheduler that polls the queue, enqueues due series
refreshes (series_schedules) and runs the nightly digest."""
import logging
from datetime import datetime

from flask import current_app

from platform_app.core.extensions import db
from platform_app.core.jobs.queue import enqueue, run_pending

log = logging.getLogger("platform.jobs")


def schedule_nightly():
    """Enqueue tonight's digest exactly once, even if several schedulers fire."""
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo(current_app.config["DISPLAY_TZ"])).date().isoformat()
    return enqueue("nightly_digest", dedupe_key=f"nightly_digest:{today}")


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
