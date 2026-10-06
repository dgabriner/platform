"""Job-queue tasks of the data layer (registered from core.jobs.init_jobs)."""
from platform_app.core.extensions import db
from platform_app.core.jobs import job, nightly_contributor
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


@job("prune_raw_archive")
def prune_raw_archive(dry_run: bool = False):
    """Apply the raw archive retention limits (CONNECTOR_RAW_ARCHIVE_MAX_AGE_DAYS / _MAX_MB)."""
    from platform_app.core.connectors.archive import prune_archive
    return prune_archive(dry_run=dry_run)


@nightly_contributor
def raw_archive_retention():
    """Nightly digest hook: prune the raw archive unless CONNECTOR_RAW_ARCHIVE_PRUNE_NIGHTLY is off."""
    from flask import current_app

    from platform_app.core.connectors.archive import prune_archive
    if not current_app.config.get("CONNECTOR_RAW_ARCHIVE_PRUNE_NIGHTLY", True):
        return {}
    r = prune_archive()
    return {"raw_archive_pruned_files": r["deleted_files"], "raw_archive_pruned_bytes": r["deleted_bytes"]}
