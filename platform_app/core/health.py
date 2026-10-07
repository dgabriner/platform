"""Health endpoints: /health (DB, job queue, data ingest, scheduler) and /health/live."""
import logging
import time
from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify
from sqlalchemy import text

from platform_app.core.extensions import db

bp = Blueprint("observability", __name__)
log = logging.getLogger("platform.health")


@bp.get("/health")
def health():
    checks, status = {}, 200
    t0 = time.perf_counter()
    try:
        db.session.execute(text("SELECT 1"))
        checks["database"] = {"status": "ok", "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                              "dialect": db.engine.dialect.name}
    except Exception as exc:  # noqa: BLE001
        db.session.rollback()
        # /health is public (Render health check, no login), so the response carries a generic
        # message only; a driver error can name the internal host or user. Detail goes to the log.
        log.warning("health database check failed", extra={"error": (str(exc).splitlines() or [""])[0],
                                                             "error_type": type(exc).__name__})
        checks["database"] = {"status": "error", "error": "database unavailable"}
        status = 503
    if status == 200:
        try:
            from platform_app.core.models import Job
            checks["jobs"] = {"queued": db.session.execute(
                db.select(db.func.count(Job.id)).where(Job.status == "queued")).scalar(),
                "failed": db.session.execute(
                db.select(db.func.count(Job.id)).where(Job.status == "failed")).scalar()}
        except Exception:  # noqa: BLE001
            db.session.rollback()
        try:
            checks["data"] = _data_check()
        except Exception:  # noqa: BLE001
            db.session.rollback()
    sched = current_app.extensions.get("scheduler")
    checks["scheduler"] = {"in_process": bool(sched and sched.running)}
    return jsonify(status="ok" if status == 200 else "error", env=current_app.config["ENV_NAME"],
                   checks=checks, time=datetime.now(timezone.utc).isoformat()), status


def _data_check():
    """Series count, the latest ingest run and refresh errors in the last 24 h (informational:
    a failing connector does not make /health return 503)."""
    from datetime import timedelta

    from platform_app.core.models import IngestRun, Series
    from platform_app.core.utils import utcnow
    last = db.session.execute(db.select(IngestRun).where(IngestRun.finished_at.is_not(None))
                              .order_by(IngestRun.id.desc()).limit(1)).scalar()
    return {
        "series": db.session.execute(db.select(db.func.count(Series.id))).scalar(),
        "last_ingest": None if last is None else {
            "status": last.status, "series": last.series_key, "finished_at": last.finished_at.isoformat() + "Z"},
        "errors_24h": db.session.execute(db.select(db.func.count(IngestRun.id)).where(
            IngestRun.status == "error", IngestRun.started_at >= utcnow() - timedelta(hours=24))).scalar(),
    }


@bp.get("/health/live")
def live():
    return jsonify(status="ok")
