"""Post-refresh callbacks. Apps register; core never imports an app.

A callback is ``fn(series, run)`` and runs after a successful refresh (status ``ok``),
including when no rows changed. Callbacks owned by a disabled app are skipped. A callback
that raises is logged and does not fail the refresh.
"""
import logging

from platform_app.core.extensions import db
from platform_app.core.registry import owned_by_enabled_app

log = logging.getLogger("platform.data")

_POST_REFRESH: list = []


def register_post_refresh(fn):
    """Register ``fn(series, run)``. The same function is stored once."""
    if fn not in _POST_REFRESH:
        _POST_REFRESH.append(fn)
    return fn


def run_post_refresh(series, run) -> None:
    for fn in list(_POST_REFRESH):
        if not owned_by_enabled_app(fn):
            continue
        try:
            fn(series, run)
        except Exception:
            db.session.rollback()
            log.warning(
                "post-refresh hook failed",
                extra={
                    "hook": getattr(fn, "__qualname__", type(fn).__name__),
                    "series_id": getattr(series, "id", None),
                },
                exc_info=True,
            )


def is_computed_series(series) -> bool:
    """True when the series is calculated from other series and must not be fetched.

    A row qualifies when its metadata has ``computed: true``, or its source is ``derived``.
    """
    meta = series.meta if isinstance(getattr(series, "meta", None), dict) else {}
    if meta.get("computed") is True:
        return True
    return (getattr(series, "source", None) or "").strip().lower() == "derived"
