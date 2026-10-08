"""Offline macro catalog for World Data (FRED fixtures plus a computed yield spread).

Seed fills any catalog series that has no observations yet by replaying recorded fixtures
through add_series and refresh_series. A second seed does not refetch or duplicate rows.
Live FRED is not called on this path: FakeTransport is installed only for the gap fill and
removed before return. The 10y-2y spread is computed from stored DGS10 and DGS2 observations.
It is not a FRED series and not a fake source.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

from flask import current_app

from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.data.observations import latest_date, upsert_observations
from platform_app.core.data.refresh import add_series, refresh_series
from platform_app.core.extensions import db

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "fred" / "macro_series.json"
# Not a credential. Present only while fixture routes are installed so the FRED connector
# will read them. Restored to the previous config value afterwards.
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


def load_bundle() -> dict:
    if not FIXTURE_PATH.is_file():
        raise FileNotFoundError(f"macro fixture missing: {FIXTURE_PATH}")
    with open(FIXTURE_PATH, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or not data:
        raise ValueError(f"macro fixture {FIXTURE_PATH.name} is empty")
    return data


def _find(source: str, external_id: str):
    from platform_app.core.models import Series
    return db.session.execute(
        db.select(Series).filter_by(source=source, external_id=external_id)).scalar()


def _obs_map(series_id: int) -> dict:
    from platform_app.core.models import Observation
    rows = db.session.execute(
        db.select(Observation.date, Observation.value).where(Observation.series_id == series_id)
    ).all()
    return {row[0]: float(row[1]) for row in rows}


@contextmanager
def fred_fixture_transport():
    """Serve the recorded FRED bundle. Unmatched requests raise (no live HTTP)."""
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
    else:
        series.title = SPREAD_TITLE
        series.units = "Percent"
        series.frequency = "Daily"
        series.meta = dict(SPREAD_META)
    upsert_observations(series.id, points, commit=False)
    return series


def ensure_macro_series():
    """Load missing catalog series from fixtures, then recompute the yield spread.

    Series that already have observations are left alone, so a later live refresh is not
    replaced by the fixture. Returns the sourced Series rows (existing or just loaded).
    """
    # Release any open write lock before connector budget claims (same as the BLS demo seed).
    db.session.commit()
    bundle = load_bundle()
    missing = []
    for external_id in bundle:
        existing = _find("fred", external_id)
        if existing is None or latest_date(existing.id) is None:
            missing.append(external_id)
    if missing:
        with fred_fixture_transport():
            for external_id in missing:
                series, _created, _note = add_series("fred", external_id)
                if latest_date(series.id) is None:
                    run = refresh_series(series, trigger="demo_seed")
                    if run.status != "ok":
                        raise RuntimeError(
                            f"macro fixture refresh failed for fred:{external_id}: "
                            f"{run.status} {run.error}")
    recompute_yield_spread()
    db.session.commit()
    return [_find("fred", external_id) for external_id in bundle]
