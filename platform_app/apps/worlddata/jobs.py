"""World Data background jobs: poll enabled RSS feeds."""
import logging

from platform_app.core.jobs import enqueue, job, nightly_contributor

log = logging.getLogger("platform.apps.worlddata.jobs")


@job("poll_worlddata_feeds")
def poll_worlddata_feeds(feed_id: int | None = None, trigger: str = "job"):
    """Fetch due (or one) RSS feeds and insert new news items (fixtures offline in tests)."""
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


@nightly_contributor
def enqueue_feed_poll():
    """Queue a feed poll from the nightly digest (deduped per UTC day)."""
    from platform_app.core.utils import utcnow
    today = utcnow().date().isoformat()
    enqueue("poll_worlddata_feeds", trigger="nightly",
            dedupe_key=f"poll_worlddata_feeds:{today}")
    return {"worlddata_feed_poll_queued": 1}
