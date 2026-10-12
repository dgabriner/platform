"""Macro series definitions for World Data, plus a computed Treasury spread.

Seed registers each FRED series (id, title, units, frequency, source URL) and the derived
10-year minus 2-year spread. It does not copy fixture observations. Those files are example
data for tests of parse and refresh only. The spread is computed from stored DGS10 and DGS2
observations when both exist, including after a successful refresh of either yield. It is
not a FRED series and not a fake source.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from flask import current_app

from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.data.hooks import register_post_refresh
from platform_app.core.data.observations import latest_date, upsert_observations
from platform_app.core.data.refresh import add_series
from platform_app.core.extensions import db
from platform_app.core.numbers import loads_finite

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "fred" / "macro_series.json"
# Not a credential. Present only while a test installs fixture routes.
FIXTURE_KEY = "worlddata-fixture"

SPREAD_SOURCE = "derived"
SPREAD_EXTERNAL_ID = "DGS10_MINUS_DGS2"
SPREAD_TITLE = "10-year minus 2-year Treasury yield"
SPREAD_META = {
    "computed": True,
    "formula": "fred:DGS10 - fred:DGS2",
    "inputs": ["fred:DGS10", "fred:DGS2"],
    "source_url": (
        "computed from https://fred.stlouisfed.org/series/DGS10 "
        "and https://fred.stlouisfed.org/series/DGS2"
    ),
}

# Public series definitions. Observations come from a later refresh, not from the example fixture.
MACRO_DEFINITIONS = (
    ("CPIAUCSL",
     "Consumer Price Index for All Urban Consumers: All Items in U.S. City Average",
     "Index 1982-1984=100", "Monthly"),
    ("PCEPILFE",
     "Personal Consumption Expenditures Excluding Food and Energy (Chain-Type Price Index)",
     "Index 2017=100", "Monthly"),
    ("UNRATE", "Unemployment Rate", "Percent", "Monthly"),
    ("DGS2",
     "Market Yield on U.S. Treasury Securities at 2-Year Constant Maturity, Quoted on an Investment Basis",
     "Percent", "Daily"),
    ("DGS10",
     "Market Yield on U.S. Treasury Securities at 10-Year Constant Maturity, Quoted on an Investment Basis",
     "Percent", "Daily"),
    ("FEDFUNDS", "Federal Funds Effective Rate", "Percent", "Monthly"),
    ("A191RL1Q225SBEA", "Real Gross Domestic Product",
     "Percent Change from Preceding Period", "Quarterly"),
    ("INDPRO", "Industrial Production: Total Index", "Index 2017=100", "Monthly"),
    ("DTWEXBGS", "Nominal Broad U.S. Dollar Index", "Index Jan 2006=100", "Daily"),
    ("DCOILWTICO", "Crude Oil Prices: West Texas Intermediate (WTI) - Cushing, Oklahoma",
     "Dollars per Barrel", "Daily"),
    ("DCOILBRENTEU", "Crude Oil Prices: Brent - Europe", "Dollars per Barrel", "Daily"),
    ("DHHNGSP", "Henry Hub Natural Gas Spot Price", "Dollars per Million BTU", "Daily"),
)


def _source_url(external_id: str) -> str:
    return f"https://fred.stlouisfed.org/series/{external_id}"


def load_bundle() -> dict:
    """Example FRED responses keyed by series id. Tests only."""
    if not FIXTURE_PATH.is_file():
        raise FileNotFoundError(f"macro fixture missing: {FIXTURE_PATH}")
    with open(FIXTURE_PATH, encoding="utf-8") as fh:
        data = loads_finite(fh.read())
    if data.get("example") is not True:
        raise ValueError(f"{FIXTURE_PATH.name} must set example to true")
    series = data.get("series")
    if not isinstance(series, dict) or not series:
        raise ValueError(f"macro fixture {FIXTURE_PATH.name} has no series")
    return series


def _find(source: str, external_id: str):
    from platform_app.core.models import Series
    return db.session.execute(
        db.select(Series).filter_by(source=source, external_id=external_id)).scalar()


def _obs_map(series_id: int) -> dict:
    from platform_app.core.models import Observation
    rows = db.session.execute(
        db.select(Observation.date, Observation.value).where(Observation.series_id == series_id)
    ).all()
    return {row[0]: float(row[1]) for row in rows}  # finite-ok: Observation.value is a Float column


def _apply_definition(series, title: str, units: str, frequency: str, source_url: str) -> None:
    """Fill metadata when the series has no observations yet. Leave a live refresh alone."""
    if latest_date(series.id) is not None:
        return
    series.title = title
    series.units = units
    series.frequency = frequency
    meta = dict(series.meta or {})
    meta.pop("example", None)
    meta["source_url"] = source_url
    series.meta = meta


@contextmanager
def fred_fixture_transport():
    """Serve the example FRED bundle. Unmatched requests raise (no live HTTP)."""
    app = current_app._get_current_object()
    prev_transport = app.extensions.get("connector_transport")
    prev_sleep = app.extensions.get("connector_sleep")
    prev_key = app.config.get("FRED_API_KEY")
    fake = FakeTransport()
    for external_id, payload in load_bundle().items():
        fake.add("/fred/series", json_body=payload["series"], params={"series_id": external_id})
        fake.add("/fred/series/observations", json_body=payload["observations"],
                 params={"series_id": external_id})
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep
    app.config["FRED_API_KEY"] = FIXTURE_KEY
    try:
        yield fake
    finally:
        app.config["FRED_API_KEY"] = prev_key
        if prev_transport is None:
            app.extensions.pop("connector_transport", None)
        else:
            app.extensions["connector_transport"] = prev_transport
        if prev_sleep is None:
            app.extensions.pop("connector_sleep", None)
        else:
            app.extensions["connector_sleep"] = prev_sleep


def recompute_yield_spread():
    """Store DGS10 minus DGS2 on dates present in both series. Returns the derived row or None."""
    from platform_app.core.models import Series

    left = _find("fred", "DGS10")
    right = _find("fred", "DGS2")
    if left is None or right is None:
        return None
    left_map, right_map = _obs_map(left.id), _obs_map(right.id)
    points = [(d, left_map[d] - right_map[d]) for d in sorted(set(left_map) & set(right_map))]
    series = _find(SPREAD_SOURCE, SPREAD_EXTERNAL_ID)
    if series is None:
        series = Series(
            source=SPREAD_SOURCE, external_id=SPREAD_EXTERNAL_ID, title=SPREAD_TITLE,
            units="Percent", frequency="Daily", meta=dict(SPREAD_META))
        db.session.add(series)
        db.session.flush()
    elif latest_date(series.id) is None or points:
        series.title = SPREAD_TITLE
        series.units = "Percent"
        series.frequency = "Daily"
        series.meta = dict(SPREAD_META)
    if points:
        upsert_observations(series.id, points, commit=False)
    return series


def _recompute_spread_after_yield_refresh(series, run) -> None:
    """After fred:DGS10 or fred:DGS2 refreshes successfully, store the spread again."""
    if getattr(run, "status", None) != "ok":
        return
    if series.source != "fred" or series.external_id not in ("DGS10", "DGS2"):
        return
    recompute_yield_spread()
    db.session.commit()


def register_refresh_hooks() -> None:
    register_post_refresh(_recompute_spread_after_yield_refresh)


register_refresh_hooks()


def ensure_macro_series():
    """Register macro definitions with no observations. Recompute the spread from stored yields.

    Does not read the example fixture and does not call the network. A series that already has
    observations keeps the metadata from its refresh.
    """
    for external_id, title, units, frequency in MACRO_DEFINITIONS:
        existing = _find("fred", external_id)
        if existing is None:
            series, _created, _note = add_series("fred", external_id, fetch_metadata=False)
        else:
            series = existing
        _apply_definition(series, title, units, frequency, _source_url(external_id))
    recompute_yield_spread()
    db.session.commit()
    return [_find("fred", external_id) for external_id, *_rest in MACRO_DEFINITIONS]
