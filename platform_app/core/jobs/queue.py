"""DB-backed job queue: @job registry, enqueue, atomic claim, run with retries."""
import contextvars
import logging
import traceback
from datetime import datetime, timedelta

from sqlalchemy import select, update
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
    """Add a job and return it. When ``dedupe_key`` already has a job, return that one instead.

    The returned job's ``deduplicated`` attribute (plain Python, not a column) is True when no
    new row was written, so a caller that lost an insert race can tell it apart."""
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
        if existing is not None:
            existing.deduplicated = True
        return existing
    log.info("job enqueued", extra={"job": name, "job_id": j.id})
    j.deduplicated = False
    return j


def claim_job(session, names, now=None) -> int | None:
    """Mark the oldest due queued job (whose task is in `names`) as running and return its id,
    or None. Does not commit: the caller commits, which releases the row lock on Postgres.

    Postgres: one `UPDATE ... WHERE id = (SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1)`, so
    concurrent workers skip rows another worker is claiming instead of waiting for it, and two
    workers never get the same job. SQLite has no row locks (one writer at a time) and no SKIP
    LOCKED: candidates are tried with a guarded `UPDATE ... WHERE status = 'queued'`, which is
    safe for one worker and still never double-claims, but is not built for many workers.
    """
    from platform_app.core.models import Job

    now = now or utcnow()
    names = list(names)
    if not names:
        return None
    jobs = Job.__table__
    due = (jobs.c.status == "queued", jobs.c.run_at <= now, jobs.c.name.in_(names))
    claimed = dict(status="running", started_at=now, attempts=jobs.c.attempts + 1)
    if session.get_bind().dialect.name == "postgresql":
        pick = (select(jobs.c.id).where(*due).order_by(jobs.c.run_at, jobs.c.id).limit(1)
                .with_for_update(skip_locked=True).scalar_subquery())
        return session.execute(update(jobs).where(jobs.c.id == pick, jobs.c.status == "queued")
                               .values(**claimed).returning(jobs.c.id)).scalar()
    for job_id in session.execute(
            select(jobs.c.id).where(*due).order_by(jobs.c.run_at, jobs.c.id).limit(5)).scalars().all():
        res = session.execute(update(jobs).where(jobs.c.id == job_id, jobs.c.status == "queued")
                              .values(**claimed))
        if res.rowcount == 1:
            return job_id
    return None


def _claim_next():
    from platform_app.core.models import Job

    # jobs of disabled apps stay queued until their app is enabled again
    job_id = claim_job(db.session, enabled_tasks())
    db.session.commit()
    if job_id is None:
        return None
    j = db.session.get(Job, job_id)
    db.session.refresh(j)  # the UPDATE bypassed the ORM; reload status and attempts
    return j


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
        retryable = getattr(exc, "retryable", True)   # e.g. a PermanentError from a connector
        if retryable and j.attempts < j.max_attempts:
            j.status = "queued"
            j.run_at = utcnow() + timedelta(seconds=10 * 2 ** (j.attempts - 1))
            log.warning("job failed; will retry", extra={"job": j.name, "job_id": j.id, "error": j.error})
        else:
            j.status = "failed"
            log.error("job failed permanently", extra={"job": j.name, "job_id": j.id, "error": j.error,
                                                       "retryable": retryable})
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
