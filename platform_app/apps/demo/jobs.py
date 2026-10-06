"""Demo background jobs + nightly digest contribution."""
import logging
from datetime import timedelta

from platform_app.core.extensions import db
from platform_app.core.jobs import job, nightly_contributor
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.apps.demo.jobs")


@job("greeting_posted")
def greeting_posted(greeting_id: int):
    """Example job triggered whenever a greeting is created."""
    from platform_app.apps.demo.models import Greeting
    g = db.session.get(Greeting, greeting_id)
    if g is None:
        return {"skipped": "greeting deleted"}
    words = len(g.message.split())
    log.info("greeting processed", extra={"greeting_id": g.id, "words": words})
    return {"greeting_id": g.id, "words": words}


@nightly_contributor
def greetings_digest():
    """Adds the last day's greeting counts to the core nightly_digest result."""
    from platform_app.apps.demo.models import Greeting
    since = utcnow() - timedelta(days=1)
    new = db.session.execute(db.select(db.func.count(Greeting.id)).where(Greeting.created_at >= since)).scalar()
    total = db.session.execute(db.select(db.func.count(Greeting.id))).scalar()
    return {"new_greetings_24h": new, "total_greetings": total}
