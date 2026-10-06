"""Job-queue tasks of the data layer (registered from core.jobs.init_jobs)."""
from platform_app.core.extensions import db
from platform_app.core.jobs import job
from platform_app.core.jobs.queue import current_job_id


@job("refresh_series")
def refresh_series_task(series_id: int, trigger: str = "job", full: bool = False):
    """Refresh one series through its connector (scheduled or on demand)."""
    from platform_app.core.data.refresh import refresh_series
    from platform_app.core.models import Series
    series = db.session.get(Series, series_id)
    if series is None:
        return {"skipped": f"series {series_id} not found"}
    run = refresh_series(series, trigger=trigger, job_id=current_job_id(), full=full, raise_errors=True)
    return {"ingest_run_id": run.id, "status": run.status, "rows_fetched": run.rows_fetched,
            "rows_upserted": run.rows_upserted, "message": run.error}


@job("enqueue_due_refreshes")
def enqueue_due_refreshes():
    """Enqueue refresh_series for every due series schedule (the scheduler also does this)."""
    from platform_app.core.data.schedules import enqueue_due
    return {"enqueued": len(enqueue_due())}
