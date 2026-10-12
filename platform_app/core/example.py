"""Which rows show the Example badge.

Two rules, nothing else:

* A row linked to a series takes its badge from that series' own ``meta`` through
  :func:`platform_app.core.badges.data_badge` (``meta.example`` gives "example data",
  ``meta.source`` + ``meta.recorded_at`` gives "recorded"). Its own text is ignored.
* A row with no series (projects, properties, recipes, news, unlinked holdings and
  commodities) is an example only when one of its texts equals a registered seed
  text exactly. Typing "(fake" into a note never badges a real row.

Callers must not describe example numbers as live market data.
"""
from platform_app.core.badges import DataBadge, data_badge

SEED_NOTE = "Fake example row from flask seed. Replace with real data."

_SEED_TEXTS: set[str] = {SEED_NOTE}


def register_seed_texts(*texts) -> None:
    """Apps call this with the exact strings their ``flask seed`` writes."""
    for text in texts:
        if isinstance(text, str) and text.strip():
            _SEED_TEXTS.add(text.strip())


def is_seed_text(*texts) -> bool:
    """True when any text equals a registered seed text exactly (after trimming)."""
    return any(isinstance(t, str) and t.strip() in _SEED_TEXTS for t in texts)


def _is_series(obj) -> bool:
    from platform_app.core.models.series import Series
    return isinstance(obj, Series)


def linked_series(obj):
    """The series a row is linked to, or None. Accepts a Series, a model with
    ``series`` / ``series_id``, or a dict with ``series_id``."""
    if obj is None:
        return None
    if _is_series(obj):
        return obj
    if isinstance(obj, dict):
        series, sid = obj.get("series"), obj.get("series_id")
    else:
        series, sid = getattr(obj, "series", None), getattr(obj, "series_id", None)
    if series is not None and _is_series(series):
        return series
    if sid is None:
        return None
    from platform_app.core.extensions import db
    from platform_app.core.models.series import Series
    return db.session.get(Series, sid)


def row_badge(obj=None, *texts):
    """Badge for one row: from its linked series' meta, else from exact seed text."""
    series = linked_series(obj)
    if series is not None:
        return data_badge(series)
    if is_seed_text(*texts):
        return DataBadge("example data")
    return None


def is_example_row(obj=None, *texts) -> bool:
    badge = row_badge(obj, *texts)
    return badge is not None and badge.state == "example data"


def mark_example_meta(series, note: str | None = None) -> bool:
    """Set ``meta.example`` on a series. Returns True when the row changed.

    Does not commit. Existing keys (including ``fake``) are kept.
    """
    meta = dict(series.meta or {})
    changed = False
    if meta.get("example") is not True:
        meta["example"] = True
        changed = True
    if note and not meta.get("note"):
        meta["note"] = note
        changed = True
    if changed:
        series.meta = meta
    return changed
