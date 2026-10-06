"""Health endpoints: /health (DB, job queue, scheduler) and /health/live."""
import time
from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify
from sqlalchemy import text

from platform_app.core.extensions import db

bp = Blueprint("observability", __name__)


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
        checks["database"] = {"status": "error", "error": str(exc).splitlines()[0]}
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
    sched = current_app.extensions.get("scheduler")
    checks["scheduler"] = {"in_process": bool(sched and sched.running)}
    return jsonify(status="ok" if status == 200 else "error", env=current_app.config["ENV_NAME"],
                   checks=checks, time=datetime.now(timezone.utc).isoformat()), status


@bp.get("/health/live")
def live():
    return jsonify(status="ok")
