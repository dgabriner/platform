"""Provenance badge for a row that carries metadata.

Three states:

* ``example data`` when ``meta["example"]`` is set
* ``recorded`` when ``meta["source"]`` and ``meta["recorded_at"]`` are both set
  (the badge shows those two values)
* none for live data, and for any row that has neither signal

An explicit example flag wins when a row also has recorded fields.
"""
from html import escape

from markupsafe import Markup

_FALSE_TEXT = frozenset({"", "0", "false", "no", "off", "none"})


def _meta(row):
    if row is None:
        return None
    if isinstance(row, dict):
        meta = row.get("meta", row.get("metadata"))
    else:
        meta = getattr(row, "meta", None)
        if meta is None:
            meta = getattr(row, "metadata", None)
    return meta if isinstance(meta, dict) else None


def _example(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in _FALSE_TEXT
    return bool(value)


def _text(value) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


class DataBadge:
    """One badge. ``state`` is ``recorded`` or ``example data``."""

    def __init__(self, state: str, source: str | None = None, recorded_at: str | None = None):
        self.state = state
        self.source = source
        self.recorded_at = recorded_at

    def __html__(self) -> Markup:
        state = escape(self.state, quote=True)
        if self.state == "recorded":
            body = (
                "recorded "
                f'<span data-badge-source>{escape(self.source or "")}</span> '
                f'<span data-badge-recorded-at>{escape(self.recorded_at or "")}</span>'
            )
        else:
            body = state
        return Markup(f'<span class="badge" data-data-badge="{state}">{body}</span>')

    def __str__(self) -> str:
        if self.state == "recorded":
            return f"recorded {self.source} {self.recorded_at}"
        return self.state


def data_badge(row):
    """Return a :class:`DataBadge`, or None for live data."""
    meta = _meta(row)
    if not meta:
        return None
    if _example(meta.get("example")):
        return DataBadge("example data")
    source = _text(meta.get("source"))
    recorded_at = _text(meta.get("recorded_at"))
    if source and recorded_at:
        return DataBadge("recorded", source, recorded_at)
    return None


def data_badge_markup(row):
    """Jinja global. Jinja prints a bare None as the text None, so live rows render blank."""
    badge = data_badge(row)
    return Markup("") if badge is None else badge
