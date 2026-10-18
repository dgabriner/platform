from datetime import datetime, timezone
from zoneinfo import ZoneInfo


def utcnow() -> datetime:
    """Naive UTC timestamp (stored in the DB as UTC)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_local(dt: datetime | None, tz: str = "America/Los_Angeles") -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(tz))


def path_for(endpoint: str, **values) -> str:
    """Site-relative URL for an endpoint, with or without a request.

    Jobs (the alert evaluator, the nightly digest) run with only an app context, where
    ``url_for`` needs SERVER_NAME. Building from the URL map keeps stored links in step
    with the routes instead of hand-written path strings."""
    from flask import current_app, has_request_context, url_for
    if has_request_context():
        return url_for(endpoint, **values)
    return current_app.url_map.bind("localhost").build(endpoint, values)


def display_today(now: datetime | None = None, tz: str | None = None):
    """Today's date in DISPLAY_TZ (the owner's calendar day), not the server's UTC day."""
    if tz is None:
        from flask import current_app
        tz = current_app.config.get("DISPLAY_TZ") or "America/Los_Angeles"
    return to_local(now or utcnow(), tz).date()


def active_display_tz(fallback: str = "America/Los_Angeles") -> str:
    """The signed-in user's timezone, or the server DISPLAY_TZ when they have not set one."""
    from flask import current_app, has_request_context

    try:
        fallback = current_app.config.get("DISPLAY_TZ", fallback)
    except RuntimeError:
        pass
    if not has_request_context():
        return fallback
    from flask_login import current_user
    if getattr(current_user, "is_authenticated", False):
        chosen = getattr(current_user, "timezone", None)
        if chosen:
            return chosen
    return fallback
