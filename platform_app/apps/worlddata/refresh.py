"""World Data refresh hooks: real feeds for schedule-catalog and the jobs tick feed poll."""
from __future__ import annotations

from datetime import datetime

from flask import current_app

from platform_app.core.extensions import db

# One poll job per 15 minute slot at most; each feed still waits its own poll_minutes.
FEED_TICK_SECONDS = 900


def schedule_catalog(*, every_seconds: int, resume: bool, network_on: bool) -> dict:
    """Ensure REAL_FEEDS rows in the default workspace (matched by url). Idempotent.

    New rows start enabled only with network on. A row the demo seed already made for the
    same url is left as it is (its name and fixture items stay)."""
    from platform_app.apps.worlddata.models.feed import Feed
    from platform_app.apps.worlddata.seed_data import REAL_FEEDS
    from platform_app.core.workspaces import ensure_default_workspace

    ws = ensure_default_workspace()
    lines = []
    for name, kind, url, poll_minutes in REAL_FEEDS:
        feed = db.session.execute(db.select(Feed).where(
            Feed.workspace_id == ws.id, Feed.url == url).limit(1)).scalar()
        if feed is None:
            db.session.add(Feed(workspace_id=ws.id, name=name, kind=kind, url=url,
                                enabled=network_on, poll_minutes=poll_minutes))
            action = "created" if network_on else "created_paused"
        elif feed.enabled:
            action = "unchanged"
        elif resume and network_on:
            feed.enabled = True
            action = "resumed"
        else:
            action = "paused"
        lines.append(f"feed {url} {action}")
    db.session.flush()
    return {"lines": lines}


def tick(*, now: datetime) -> dict:
    """Enqueue poll_worlddata_feeds once per slot. No-op with network off."""
    if not current_app.config.get("CONNECTOR_ALLOW_NETWORK", False):
        return {"app": "worlddata", "feeds": "network_off"}
    from platform_app.core.jobs.queue import enqueue
    slot = int(now.timestamp()) // FEED_TICK_SECONDS if now.tzinfo else \
        int((now - datetime(1970, 1, 1)).total_seconds()) // FEED_TICK_SECONDS
    job = enqueue("poll_worlddata_feeds", dedupe_key=f"poll_worlddata_feeds:{slot}")
    return {"app": "worlddata", "feeds": "exists" if getattr(job, "deduplicated", False) else "queued"}
