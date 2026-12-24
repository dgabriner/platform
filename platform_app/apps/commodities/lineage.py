"""Price basis, source, freshness, and reliability for one commodity row.

Retail, wholesale, futures, farm, supplier, example, and proxy prices stay labeled.
A Pink Sheet stand-in is never described as the input's own price.
"""
from __future__ import annotations

from datetime import date

from platform_app.apps.commodities.sources import AUTHENTIC_SOURCES, placeholder_note

PRICE_BASES = (
    "example", "retail", "wholesale", "futures", "farm", "proxy", "supplier", "unknown",
)

FREQUENCY_STALE_DAYS = {
    "daily": 5,
    "weekly": 16,
    "monthly": 50,
    "quarterly": 120,
    "annual": 400,
}


def lineage_for(commodity, series=None, *, today: date | None = None, latest_date: date | None = None) -> dict:
    """Display lineage for one commodity. `series` is the linked core Series or None."""
    today = today or date.today()
    placeholder = placeholder_note(commodity.name)
    authentic = AUTHENTIC_SOURCES.get(commodity.name)
    basis = (commodity.price_basis or "").strip().lower() or _infer_basis(commodity, series, placeholder)
    frequency = (commodity.frequency or (series.frequency if series is not None else "") or "").strip().lower()
    currency = (commodity.currency or "USD").strip().upper() or "USD"
    source = None
    source_key = None
    if series is not None:
        source = series.source
        source_key = series.key
    elif commodity.series_source or commodity.series_key:
        source = commodity.series_source
        source_key = f"{commodity.series_source or '?'}:{commodity.series_key or '?'}"
    age_days = None
    stale = False
    if latest_date is not None:
        age_days = (today - latest_date).days
        limit = FREQUENCY_STALE_DAYS.get(_freq_key(frequency), 50)
        stale = age_days > limit
    reliability, reliability_note = _reliability(basis, series, placeholder, stale)
    return {
        "price_basis": basis,
        "basis_label": _basis_label(basis),
        "currency": currency,
        "frequency": frequency or "unknown",
        "source": source,
        "source_key": source_key,
        "placeholder": placeholder,
        "authentic": authentic,
        "age_days": age_days,
        "stale": stale,
        "reliability": reliability,
        "reliability_note": reliability_note,
        "lineage_note": commodity.lineage_note or _default_note(basis, placeholder, authentic),
        "interchange_warning": (
            "Do not treat example, proxy, retail, wholesale, futures, farm, and supplier prices as the same number."
        ),
    }


def _infer_basis(commodity, series, placeholder) -> str:
    name = commodity.name or ""
    if "(fake)" in name.lower() or (series is not None and (series.source == "fake" or (series.meta or {}).get("example"))):
        return "example"
    if placeholder and series is not None and series.source == "pinksheet":
        return "proxy"
    if series is not None and series.source == "bls":
        return "retail"
    if series is not None and series.source == "usda":
        return "farm"
    if series is not None and series.source in {"pinksheet", "fred", "eia"}:
        return "wholesale"
    return "unknown"


def _basis_label(basis: str) -> str:
    return {
        "example": "example data",
        "retail": "retail average",
        "wholesale": "wholesale benchmark",
        "futures": "futures",
        "farm": "farm price",
        "proxy": "proxy, not this input",
        "supplier": "supplier quote",
        "unknown": "basis unknown",
    }.get(basis, basis)


def _reliability(basis, series, placeholder, stale) -> tuple[str, str]:
    if basis == "proxy" or placeholder and basis != "example":
        return "low", "Catalog source is a stand-in. Do not purchase from this number."
    if basis == "example":
        return "low", "Example or fixture series for demo and tests."
    if stale:
        return "low", "Latest observation is older than the expected release window."
    if series is None:
        return "low", "No series linked."
    meta = series.meta or {}
    if meta.get("example"):
        return "low", "Series is marked example data."
    if meta.get("recorded_at"):
        return "medium", "Recorded fixture, not a live refresh."
    return "high", "Stored observation from the named source."


def _freq_key(frequency: str) -> str:
    text = (frequency or "").lower()
    for key in FREQUENCY_STALE_DAYS:
        if key in text:
            return key
    if text in {"d", "day"}:
        return "daily"
    if text in {"w", "week"}:
        return "weekly"
    if text in {"m", "month"}:
        return "monthly"
    return "monthly"


def _default_note(basis, placeholder, authentic) -> str:
    parts = []
    if placeholder:
        parts.append(f"Placeholder catalog mapping: {placeholder}.")
    if authentic:
        parts.append(
            f"Authentic candidate: {authentic['source']}:{authentic['external_id']} "
            f"({authentic['basis']}, {authentic['unit']})."
        )
    if basis == "retail":
        parts.append("Retail averages are not bakery wholesale invoices.")
    return " ".join(parts)
