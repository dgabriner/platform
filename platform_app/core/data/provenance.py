"""Series provenance on top of core ``data_badge``.

Example rows (``meta.example``, or source ``fake``) badge as example data.
Recorded rows (``meta.source`` and ``meta.recorded_at``) badge as recorded,
with that source and date. Live data shows no badge. A successful connector
refresh drops ``meta.example`` so a later live pull is not still marked example.
"""
from __future__ import annotations

from markupsafe import Markup

from platform_app.core.badges import DataBadge, data_badge


def is_example_series(series) -> bool:
    """True for synthetic demo rows and any series still marked example."""
    if series is None:
        return False
    if getattr(series, "source", None) == "fake":
        return True
    badge = data_badge(series)
    return badge is not None and badge.state == "example data"


def series_badge(series):
    """``data_badge`` for a series. Source ``fake`` is example data even if the flag was dropped."""
    if series is None:
        return None
    if getattr(series, "source", None) == "fake":
        badge = data_badge(series)
        if badge is not None and badge.state == "example data":
            return badge
        return DataBadge("example data")
    return data_badge(series)


def series_badge_markup(series):
    """Jinja global. A live series renders blank, not the text None."""
    badge = series_badge(series)
    return Markup("") if badge is None else badge


def clear_example_meta(series) -> bool:
    """Drop ``meta.example`` after a successful fetch. Does not commit.

    Other metadata keys stay. Live data then shows no badge. Returns True when
    the row changed.
    """
    raw = getattr(series, "meta", None)
    if not isinstance(raw, dict) or not raw.get("example"):
        return False
    meta = dict(raw)
    meta.pop("example", None)
    series.meta = meta
    return True
