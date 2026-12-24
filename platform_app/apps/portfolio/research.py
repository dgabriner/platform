"""Macro research tiles from stored series only. Never the network.

Freshness is the age of the latest observation in calendar days. A series with no
observations is waiting. Transformations are applied to the latest value for display.
"""
from datetime import date

from platform_app.apps.portfolio.dashboard import MACRO_SERIES, macro_tiles
from platform_app.core.data.summary import series_price_summary
from platform_app.core.extensions import db
from platform_app.core.numbers import finite

# Extra research series beyond the C5 dashboard. Shown when stored.
RESEARCH_SERIES = MACRO_SERIES + (
    ("fred", "DGS3MO", "3-month Treasury yield (FRED)"),
    ("fred", "DGS5", "5-year Treasury yield (FRED)"),
    ("fred", "DGS30", "30-year Treasury yield (FRED)"),
    ("fred", "T10YIE", "10-year breakeven inflation (FRED)"),
    ("fred", "BAMLC0A0CM", "US corporate OAS (FRED)"),
    ("fred", "BAMLH0A0HYM2", "US high-yield OAS (FRED)"),
    ("fred", "WALCL", "Fed balance sheet (FRED)"),
    ("fred", "M2SL", "M2 money stock (FRED)"),
    ("fred", "DEXMXUS", "USD/MXN (FRED)"),
    ("fred", "CBBTCUSD", "Bitcoin (FRED)"),
    ("fake", "FAKE-GOLD-DEMO", "Example gold (fake demo series)"),
    ("fake", "FAKE-BTC-DEMO", "Example bitcoin (fake demo series)"),
    ("fake", "FAKE-USDMXN-DEMO", "Example USD/MXN (fake demo series)"),
    ("fake", "FAKE-DGS10-DEMO", "Example 10-year yield (fake demo series)"),
)

TRANSFORMS = ("level", "change", "pct_change", "yoy")


def _freshness(latest_date, as_of: date):
    if latest_date is None:
        return None
    if isinstance(latest_date, str):
        latest_date = date.fromisoformat(latest_date[:10])
    return (as_of - latest_date).days


def research_tiles(as_of: date | None = None) -> list[dict]:
    """Stored research series with freshness. Missing series are left out."""
    from platform_app.core.models import Series

    as_of = as_of or date.today()
    wanted = {(src, ext): label for src, ext, label in RESEARCH_SERIES}
    rows = db.session.execute(db.select(Series).where(
        Series.source.in_({s for s, _ in wanted}),
        Series.external_id.in_({e for _, e in wanted}))).scalars()
    found = {(s.source, s.external_id): s for s in rows if (s.source, s.external_id) in wanted}
    tiles = []
    seen = set()
    for src, ext, label in RESEARCH_SERIES:
        if (src, ext) in seen:
            continue
        seen.add((src, ext))
        series = found.get((src, ext))
        if series is None:
            continue
        summary = series_price_summary(series.id)
        if summary is None:
            tiles.append({"series": series, "label": label, "latest": None, "latest_date": None,
                          "change_1y_pct": None, "freshness_days": None,
                          "waiting": "Waiting on a live fetch", "stale": False})
            continue
        latest_date = summary["latest_date"]
        age = _freshness(latest_date, as_of)
        tiles.append({
            "series": series, "label": label, "units": series.units,
            "latest": summary["latest"], "latest_date": latest_date,
            "change_1y_pct": summary["change_1y_pct"],
            "freshness_days": age, "waiting": None,
            "stale": age is not None and age > 10,
        })
    return tiles


def transform_value(latest, previous, kind):
    latest = finite(latest)
    previous = finite(previous)
    if kind == "level" or kind not in TRANSFORMS:
        return latest
    if latest is None or previous is None:
        return None
    if kind == "change":
        return latest - previous
    if previous == 0:
        return None
    return (latest / previous - 1.0) * 100.0


def overview_macro():
    """Keep the C5 dashboard tiles for Overview."""
    return macro_tiles()
