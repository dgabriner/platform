"""Tiny DB-backed job queue + APScheduler (no Redis required).

    from platform_app.core.jobs import enqueue, job

    @job("send_report")
    def send_report(user_id): ...

    enqueue("send_report", user_id=3)                 # run ASAP
    enqueue("send_report", run_at=dt, user_id=3)      # run later
    enqueue("nightly", dedupe_key="nightly:2026-10-05")  # at most once per key

Workers claim jobs atomically (UPDATE ... WHERE status='queued'), so several gunicorn workers
or a separate `flask worker` process can poll the same table safely. Failed jobs are retried
with exponential backoff up to `max_attempts`.
"""
import logging
import traceback
from datetime import datetime, timedelta

from flask import current_app
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.jobs")
TASKS: dict = {}
NIGHTLY_CONTRIBUTORS: list = []  # fn() -> dict merged into the nightly_digest result


def job(name: str):
    def decorator(fn):
        TASKS[name] = fn
        return fn
    return decorator


def nightly_contributor(fn):
    """Register fn() -> dict to be merged into the core nightly_digest job's result."""
    if fn not in NIGHTLY_CONTRIBUTORS:
        NIGHTLY_CONTRIBUTORS.append(fn)
    return fn


def enqueue(name: str, *, run_at: datetime | None = None, dedupe_key: str | None = None,
            max_attempts: int = 3, **payload):
    from platform_app.core.models import Job

    if name not in TASKS:
        raise KeyError(f"Unknown job {name!r}; registered: {sorted(TASKS)}")
    j = Job(name=name, payload=payload, run_at=run_at or utcnow(), dedupe_key=dedupe_key,
            max_attempts=max_attempts)
    db.session.add(j)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing = db.session.execute(db.select(Job).filter_by(dedupe_key=dedupe_key)).scalar()
        log.info("job deduplicated", extra={"job": name, "dedupe_key": dedupe_key})
        return existing
    log.info("job enqueued", extra={"job": name, "job_id": j.id})
    return j


def _claim_next():
    from platform_app.core.models import Job

    now = utcnow()
    for job_id in db.session.execute(
            db.select(Job.id).where(Job.status == "queued", Job.run_at <= now)
            .order_by(Job.run_at, Job.id).limit(5)).scalars().all():
        res = db.session.execute(
            update(Job).where(Job.id == job_id, Job.status == "queued")
            .values(status="running", started_at=now, attempts=Job.attempts + 1))
        db.session.commit()
        if res.rowcount == 1:
            return db.session.get(Job, job_id)
    return None


def run_job(j):
    fn = TASKS.get(j.name)
    try:
        if fn is None:
            raise KeyError(f"No task registered for {j.name!r}")
        result = fn(**(j.payload or {}))
        j.status, j.result, j.error = "done", result, None
        log.info("job done", extra={"job": j.name, "job_id": j.id})
    except Exception as exc:  # noqa: BLE001
        db.session.rollback()
        j.error = "".join(traceback.format_exception_only(type(exc), exc)).strip()
        if j.attempts < j.max_attempts:
            j.status = "queued"
            j.run_at = utcnow() + timedelta(seconds=10 * 2 ** (j.attempts - 1))
            log.warning("job failed; will retry", extra={"job": j.name, "job_id": j.id, "error": j.error})
        else:
            j.status = "failed"
            log.error("job failed permanently", extra={"job": j.name, "job_id": j.id, "error": j.error})
            from platform_app.core.observability import alert
            alert(f"Job {j.name} #{j.id} failed", {"error": j.error, "attempts": j.attempts})
    j.finished_at = utcnow()
    db.session.commit()
    return j


def run_pending(max_jobs: int = 50) -> int:
    """Run up to `max_jobs` due jobs in this process. Returns how many ran."""
    ran = 0
    while ran < max_jobs:
        j = _claim_next()
        if j is None:
            break
        run_job(j)
        ran += 1
    return ran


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
                run_pending()
            finally:
                db.session.remove()

    sched.add_job(poll, "interval", seconds=app.config["JOB_POLL_SECONDS"], id="poll-queue")
    sched.add_job(nightly, "cron", hour=app.config["NIGHTLY_HOUR"], minute=0, id="nightly-digest")
    return sched


def init_jobs(app):
    from platform_app.core import registry
    from platform_app.core.jobs import tasks  # noqa: F401  (register core task functions)
    for name in registry.app_names():
        registry.import_submodules(name, "jobs")  # register each app's tasks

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
