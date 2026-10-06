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


@job("greeting_posted")
def greeting_posted(greeting_id: int):
    """Example job triggered whenever a greeting is created."""
    from platform_app.core.models import Greeting
    g = db.session.get(Greeting, greeting_id)
    if g is None:
        return {"skipped": "greeting deleted"}
    words = len(g.message.split())
    log.info("greeting processed", extra={"greeting_id": g.id, "words": words})
    return {"greeting_id": g.id, "words": words}


@job("nightly_digest")
def nightly_digest(prune_days: int = 30):
    """Nightly scheduled task: count the last day's greetings and prune old finished jobs."""
    from platform_app.core.models import Greeting, Job
    since = utcnow() - timedelta(days=1)
    new = db.session.execute(db.select(db.func.count(Greeting.id)).where(Greeting.created_at >= since)).scalar()
    total = db.session.execute(db.select(db.func.count(Greeting.id))).scalar()
    cutoff = utcnow() - timedelta(days=prune_days)
    pruned = db.session.execute(db.delete(Job).where(Job.status == "done", Job.finished_at < cutoff)).rowcount
    db.session.commit()
    log.info("nightly digest", extra={"new_greetings": new, "total_greetings": total, "pruned_jobs": pruned})
    return {"new_greetings_24h": new, "total_greetings": total, "pruned_jobs": pruned}


@job("always_fails")
def always_fails():
    """Demo/test job that raises, to exercise retries + alerting."""
    raise RuntimeError("this job always fails")
