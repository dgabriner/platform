"""Registered background tasks. Add your own with @job("name")."""
import logging
from datetime import timedelta

from platform_app.core.extensions import db
from platform_app.core.jobs import job
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.jobs.tasks")


@job("welcome_email")
def welcome_email(user_id: int):
    """Example job: would send a welcome email (logs instead; no mail provider configured)."""
    from platform_app.core.models import User
    user = db.session.get(User, user_id)
    if user is None:
        return {"skipped": "user not found"}
    log.info("welcome email (dev: logged, not sent)", extra={"user_id": user.id, "email": user.email})
    return {"sent_to": user.email, "delivered": False, "mode": "log-only"}


@job("nightly_digest")
def nightly_digest(prune_days: int = 30):
    """Nightly scheduled task: collect each app's @nightly_contributor stats, prune old finished jobs."""
    from platform_app.core.jobs import enabled_nightly_contributors
    from platform_app.core.models import Job
    result = {}
    for contribute in enabled_nightly_contributors():  # core + enabled apps only
        result.update(contribute() or {})
    cutoff = utcnow() - timedelta(days=prune_days)
    pruned = db.session.execute(db.delete(Job).where(Job.status == "done", Job.finished_at < cutoff)).rowcount
    db.session.commit()
    result["pruned_jobs"] = pruned
    from platform_app.core.notify.digest import run_email_digest
    digest = run_email_digest()
    if digest:
        result.update(digest)
    log.info("nightly digest", extra={"digest": result})
    return result


@job("always_fails")
def always_fails():
    """Demo/test job that raises, to exercise retries + alerting."""
    raise RuntimeError("this job always fails")
