"""World Data refresh hooks: real feeds for schedule-catalog and the jobs tick feed poll."""
from __future__ import annotations

from datetime import datetime

from flask import current_app

from platform_app.core.extensions import db

# One poll job per 15 minute slot at most; each feed still waits its own poll_minutes.
FEED_TICK_SECONDS = 900


def schedule_catalog(*, every_seconds: int, resume: bool, network_on: bool, pause: bool = False) -> dict:
    """Ensure REAL_FEEDS rows in the default workspace (matched by url). Idempotent.

    New rows start enabled only with network on. A row the demo seed already made for the
    same url stays a separate demo row (is_demo); real rows never share its fixture items.
    ``pause`` turns real rows off (used when network is being turned off)."""
    from platform_app.apps.worlddata.models.feed import Feed
    from platform_app.apps.worlddata.seed_data import DEMO_FEEDS, REAL_FEEDS
    from platform_app.core.workspaces import ensure_default_workspace

    ws = ensure_default_workspace()
    lines = []
    for name, kind, url, poll_minutes in REAL_FEEDS:
        feed = db.session.execute(db.select(Feed).where(
            Feed.workspace_id == ws.id, Feed.url == url,
            Feed.name.not_in([row[0] for row in DEMO_FEEDS]),
            db.or_(Feed.name.in_([row[0] for row in REAL_FEEDS]), Feed.is_demo.is_(False))
        ).limit(1)).scalar()
        if feed is not None:
            feed.is_demo = False
        if pause:
            if feed is not None and feed.enabled:
                feed.enabled = False
                action = "paused_now"
            else:
                action = "paused" if feed is not None else "absent"
        elif feed is None:
            db.session.add(Feed(workspace_id=ws.id, name=name, kind=kind, url=url,
                                enabled=network_on, poll_minutes=poll_minutes, is_demo=False))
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
