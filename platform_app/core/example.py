"""Fixture and demo-seed values are examples, never a live reading.

Series rows carry ``meta["example"]`` (``meta.example``). Pages show a visible Example
badge and ``data-meta="example"`` on the same values. Callers must not describe those
numbers as live market data.
"""

_MARKERS = ("(fake", "fake example", "fake demo", "demo fixture", "browser fixture")


def looks_like_example(*texts, series=None) -> bool:
    """True when text or a series row is demo seed or a fixture, not a live reading."""
    if series is not None:
        meta = getattr(series, "meta", None) or {}
        if meta.get("example") or meta.get("fake"):
            return True
        source = getattr(series, "source", None) or ""
        external = getattr(series, "external_id", None) or ""
        if source == "fake" or str(external).startswith("FAKE-"):
            return True
    for text in texts:
        if text is None:
            continue
        folded = str(text).lower()
        if any(marker in folded for marker in _MARKERS):
            return True
    return False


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
