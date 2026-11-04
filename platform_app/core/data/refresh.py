"""Add series and refresh them through their connector, logging one IngestRun per attempt.

    s, created = add_series("fred", "DGS10")             # metadata fetched if FRED_API_KEY is set
    run = refresh_series(s, trigger="cli")                 # returns the IngestRun
    run.status  # "ok", "error", "not_configured", "budget_exhausted" or "computed"

An unconfigured connector never raises: the run is stored as not_configured with a message
saying which variable to set. A connector whose daily request budget is spent (or would be by
this refresh) never raises either: the run is stored as budget_exhausted before any request
goes out, or as soon as the budget runs out mid-run, and the job ends without retries. With raise_errors=True (used by the refresh_series job) other
failures are re-raised after the run is stored, so the job queue retries with backoff and
alerts on the final failure. NotFound (the source has no such series) is stored, not raised.
"""
import logging
from datetime import date, timedelta

from platform_app.core.connectors import BudgetExhausted, NotConfigured, NotFound, PermanentError, get_connector
from platform_app.core.connectors.budget import check_budget
from platform_app.core.data.hooks import is_computed_series, run_post_refresh
from platform_app.core.data.observations import latest_date, normalize_points, upsert_observations
from platform_app.core.data.provenance import clear_example_meta
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.data")


class DataError(Exception):
    pass


def find_series(ref):
    """Series by id, "source:external_id", or a unique external id."""
    from platform_app.core.models import Series
    ref = str(ref).strip()
    if ref.isdigit():
        return db.session.get(Series, int(ref))
    if ":" in ref:
        source, ext = ref.split(":", 1)
        return db.session.execute(db.select(Series).filter_by(source=source, external_id=ext)).scalar()
    found = db.session.execute(db.select(Series).filter_by(external_id=ref)).scalars().all()
    if len(found) > 1:
        raise DataError(f"{ref!r} exists in several sources; use source:{ref}")
    return found[0] if found else None


def apply_meta(series, meta) -> None:
    series.title = (meta.title or series.title or "")[:500]
    series.units = (meta.units or series.units or "")[:200]
    series.frequency = (meta.frequency or series.frequency or "")[:60]
    series.meta = dict(meta.metadata or {})


def add_series(source: str, external_id: str, *, fetch_metadata: bool = True):
    """Create (or return the existing) series. Returns (series, created, note): note says why
    metadata was not fetched, if it was not. Raises DataError / KeyError on bad input and
    connector errors (for example an unknown FRED id) when fetching metadata."""
    from platform_app.core.models import Series
    source, external_id = (source or "").strip().lower(), (external_id or "").strip()
    if not external_id or len(external_id) > 200:
        raise DataError("external_id is required (at most 200 characters)")
    connector = get_connector(source)  # KeyError for an unknown connector
    existing = db.session.execute(db.select(Series).filter_by(source=source, external_id=external_id)).scalar()
    if existing is not None:
        return existing, False, None
    s = Series(source=source, external_id=external_id, title=external_id)
    note = None
    if not fetch_metadata:
        note = "metadata not fetched (asked not to); it is filled in by the first refresh"
    elif not connector.is_configured():
        note = connector.not_configured_message() + "; metadata is filled in by the first refresh after that"
    else:
        apply_meta(s, connector.fetch_series(external_id))
    db.session.add(s)
    db.session.commit()
    log.info("series added", extra={"series_id": s.id, "series": s.key, "metadata_fetched": note is None})
    return s, True, note


def _computed_run(series, *, trigger: str, job_id: int | None):
    """Store a non-error run for a series that is calculated, not fetched."""
    from platform_app.core.models import IngestRun
    now = utcnow()
    run = IngestRun(
        connector=series.source, series_id=series.id, series_key=series.key, trigger=trigger,
        job_id=job_id, status="computed", started_at=now, finished_at=now,
        error="computed, not fetched")
    db.session.add(run)
    db.session.commit()
    log.info("ingest run finished", extra={
        "ingest_run_id": run.id, "connector": run.connector, "series": run.series_key, "trigger": trigger,
        "status": run.status, "rows_fetched": 0, "rows_upserted": 0, "http_requests": 0,
        "cache_hits": 0, "duration_ms": run.duration_ms, "error": run.error})
    return run


def refresh_series(series, *, trigger: str = "manual", job_id: int | None = None, full: bool = False,
                   raise_errors: bool = False, since_floor: date | None = None):
    """Fetch new observations for `series` (and metadata when missing or full=True).

    A computed series (metadata ``computed`` true, or source ``derived``) is not fetched.
    Its run is stored as ``computed`` with message ``computed, not fetched``.

    ``since_floor`` is the first-pull window when the series has no observations yet
    (BLS v1 is 10 years per query). Later runs use the connector lookback instead.
    """
    from platform_app.core.models import IngestRun
    if is_computed_series(series):
        return _computed_run(series, trigger=trigger, job_id=job_id)
    run = IngestRun(connector=series.source, series_id=series.id, series_key=series.key, trigger=trigger,
                    job_id=job_id, status="running", started_at=utcnow())
    db.session.add(run)
    db.session.commit()
    run_id, series_id = run.id, series.id
    connector = None
    try:
        connector = get_connector(series.source)
        connector.client.ingest_run_id = run_id   # links archived raw responses to this run
        connector.require_configured()
        connector.client.bypass_cache = full   # a full refresh always asks the source
        need_meta = full or not series.meta or series.title in ("", series.external_id)
        check_budget(connector, connector.estimate_requests(need_meta))
        since = None
        newest = None if full else latest_date(series_id)
        if newest is not None:
            since = newest - timedelta(days=connector.lookback_days)
        elif since_floor is not None:
            since = since_floor
        # Fetch everything first, then write: nothing is pending in the session while requests
        # (and their budget claims, which commit on their own connection) are in flight.
        meta = connector.fetch_series(series.external_id) if need_meta else None
        times = getattr(connector.client, "fetched_times", None)
        mark = len(times) if times is not None else 0
        points = connector.fetch_observations(series.external_id, since=since)
        # When the source answered: a cache hit carries its entry's own fetched_at, so values
        # served from the cache are not stamped as fresher than they are. Oldest response wins.
        oldest = connector.client.oldest_fetched_since(mark) if times is not None else None
        fetched_at = oldest or utcnow()
        if meta is not None:
            apply_meta(series, meta)
        # Drop fixture provenance (meta.example) only when the source sent rows that survive
        # validation (the same set the writer stores). An empty or all-invalid success proves
        # nothing about the stored values, so the flag stays.
        raw = [(p.date, p.value) for p in points]
        if normalize_points(raw):
            clear_example_meta(series)
        run.since = since
        run.rows_fetched = len(points)
        run.rows_upserted = upsert_observations(series_id, raw, commit=False, fetched_at=fetched_at)
        series.last_fetched = fetched_at
        run.status = "ok"
        error = None
    except NotConfigured as exc:
        db.session.rollback()
        run = db.session.get(IngestRun, run_id)
        run.status, run.error, error = "not_configured", str(exc), None
    except BudgetExhausted as exc:   # retrying today cannot help: store it and end cleanly
        db.session.rollback()
        run = db.session.get(IngestRun, run_id)
        run.status, run.error, error = "budget_exhausted", str(exc), None
    except Exception as exc:  # noqa: BLE001  (stored on the run, then re-raised if asked)
        db.session.rollback()
        run = db.session.get(IngestRun, run_id)
        msg = f"{type(exc).__name__}: {exc}"
        run.status, run.error, error = "error", connector.redact(msg) if connector else msg, exc
    run.http_requests = connector.client.requests if connector else 0
    run.finished_at = utcnow()
    db.session.commit()
    level = logging.INFO if run.status == "ok" else logging.WARNING
    log.log(level, "ingest run finished", extra={
        "ingest_run_id": run.id, "connector": run.connector, "series": run.series_key, "trigger": trigger,
        "status": run.status, "rows_fetched": run.rows_fetched, "rows_upserted": run.rows_upserted,
        "http_requests": run.http_requests, "cache_hits": connector.client.cache_hits if connector else 0,
        "duration_ms": run.duration_ms, "error": run.error})
    if run.status == "ok" and run.rows_upserted:
        _queue_alert_evaluation(series_id, trigger)
    if run.status == "ok":
        run_post_refresh(series, run)
    if error is not None and raise_errors and not isinstance(error, NotFound):  # retrying cannot help
        failure = DataError(f"refresh of {run.series_key} failed (ingest run #{run.id}): {run.error}")
        failure.retryable = not isinstance(error, PermanentError)   # the job queue reads this
        raise failure from None
    return run


def _queue_alert_evaluation(series_id: int, trigger: str) -> None:
    """New or changed observations: queue an evaluate_alerts job when enabled alert rules watch
    this series (core.alerts). A failure here is logged and never fails the refresh."""
    from platform_app.core.alerts.evaluator import enqueue_evaluation
    try:
        enqueue_evaluation([series_id], trigger=f"refresh:{trigger}")
    except Exception:  # noqa: BLE001
        db.session.rollback()
        log.warning("could not queue alert evaluation", extra={"series_id": series_id}, exc_info=True)
