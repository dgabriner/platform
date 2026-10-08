"""World Data background jobs: poll enabled RSS and browser_page feeds."""
import logging

from platform_app.apps.worlddata.macro_series import register_refresh_hooks
from platform_app.core.jobs import job

register_refresh_hooks()

log = logging.getLogger("platform.apps.worlddata.jobs")


@job("poll_worlddata_feeds")
def poll_worlddata_feeds(feed_id: int | None = None, trigger: str = "job"):
    """Fetch due (or one) RSS/browser_page feeds and insert news items (fixtures offline in tests).

    Enqueue via `flask jobs enqueue poll_worlddata_feeds` or POST /api/v1/feeds/<id>/poll.
    Not hooked to nightly_digest: a contributor that enqueues would change digest result
    shape and pending job counts expected by core job tests.
    """
    from platform_app.apps.worlddata.models.feed import Feed
    from platform_app.apps.worlddata.rss import ingest_feed, poll_due_feeds
    from platform_app.core.extensions import db

    if feed_id is not None:
        feed = db.session.get(Feed, feed_id)
        if feed is None:
            return {"skipped": "feed not found", "trigger": trigger}
        out = ingest_feed(feed, commit=True)
        out["trigger"] = trigger
        log.info("worlddata feed polled", extra=out)
        return out
    out = poll_due_feeds()
    out["trigger"] = trigger
    log.info("worlddata feeds polled", extra=out)
    return out
