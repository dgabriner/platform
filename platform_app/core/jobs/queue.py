"""DB-backed job queue: @job registry, enqueue, atomic claim, run with retries."""
import contextvars
import logging
import traceback
from datetime import datetime, timedelta

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.jobs")
TASKS: dict = {}
NIGHTLY_CONTRIBUTORS: list = []  # fn() -> dict merged into the nightly_digest result
_CURRENT_JOB_ID = contextvars.ContextVar("current_job_id", default=None)


def current_job_id() -> int | None:
    """Id of the job whose task is running right now (None outside run_job)."""
    return _CURRENT_JOB_ID.get()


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


def enabled_tasks() -> dict:
    """Tasks usable by the current app: core tasks + tasks of enabled apps.

    TASKS is process-global (decorators run at import), so tasks of an app that is disabled
    for this Flask app may still be present; they are filtered out here."""
    from platform_app.core.registry import owned_by_enabled_app
    return {n: fn for n, fn in TASKS.items() if owned_by_enabled_app(fn)}


def enabled_nightly_contributors() -> list:
    from platform_app.core.registry import owned_by_enabled_app
    return [fn for fn in NIGHTLY_CONTRIBUTORS if owned_by_enabled_app(fn)]


def enqueue(name: str, *, run_at: datetime | None = None, dedupe_key: str | None = None,
            max_attempts: int = 3, **payload):
    from platform_app.core.models import Job

    tasks = enabled_tasks()
    if name not in tasks:
        raise KeyError(f"Unknown job {name!r} (or its app is disabled); available: {sorted(tasks)}")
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
            # jobs of disabled apps stay queued until their app is enabled again
            db.select(Job.id).where(Job.status == "queued", Job.run_at <= now,
                                    Job.name.in_(list(enabled_tasks())))
            .order_by(Job.run_at, Job.id).limit(5)).scalars().all():
        res = db.session.execute(
            update(Job).where(Job.id == job_id, Job.status == "queued")
            .values(status="running", started_at=now, attempts=Job.attempts + 1))
        db.session.commit()
        if res.rowcount == 1:
            return db.session.get(Job, job_id)
    return None


def run_job(j):
    fn = enabled_tasks().get(j.name)
    token = _CURRENT_JOB_ID.set(j.id)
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
    finally:
        _CURRENT_JOB_ID.reset(token)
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
