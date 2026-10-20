"""Tiny DB-backed job queue + APScheduler (no Redis required).

    from platform_app.core.jobs import enqueue, job

    @job("send_report")
    def send_report(user_id): ...

    enqueue("send_report", user_id=3)                 # run ASAP
    enqueue("send_report", run_at=dt, user_id=3)      # run later
    enqueue("nightly", dedupe_key="nightly:2026-10-05")  # at most once per key

Workers claim jobs atomically: on Postgres with `SELECT ... FOR UPDATE SKIP LOCKED`, so several
gunicorn workers or `flask worker` processes poll the same table without waiting on each other
and never get the same job; on SQLite with a guarded `UPDATE ... WHERE status='queued'` (safe,
meant for one worker). Failed jobs are retried
with exponential backoff up to `max_attempts`.
"""
from platform_app.core.jobs.queue import (  # noqa: F401  (public API)
    NIGHTLY_CONTRIBUTORS, TASKS, claim_job, enabled_nightly_contributors, enabled_tasks, enqueue, job,
    nightly_contributor, run_job, run_pending,
)
from platform_app.core.jobs.scheduler import build_scheduler, init_jobs, schedule_nightly, tick  # noqa: F401
