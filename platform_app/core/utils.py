from datetime import datetime, timezone
from zoneinfo import ZoneInfo


def utcnow() -> datetime:
    """Naive UTC timestamp (stored in the DB as UTC)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_local(dt: datetime | None, tz: str = "America/Los_Angeles") -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(tz))
