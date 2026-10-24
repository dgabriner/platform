"""Dev/demo BLS CPI series from recorded fixtures (no network).

Idempotent. Used by `flask seed` and `scripts/demo.sh` so the morning demo always has
CUUR0000SA0 with observations. Installs FakeTransport only for the duration of the seed;
unmatched requests raise, so nothing can slip onto the real BLS API.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from flask import current_app

from platform_app.core.connectors.bls import parse_points
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.data.observations import latest_date, upsert_observations
from platform_app.core.example import mark_example_meta
from platform_app.core.data.refresh import add_series, refresh_series
from platform_app.core.extensions import db

CPI = "CUUR0000SA0"
DEMO_TITLE = "CPI-U All items, U.S. city average (BLS demo fixture)"
# Shipped with the app (not tests/), so the demo works without the tests tree.
_FIX = Path(__file__).resolve().parent / "fixtures" / "bls"
_V1_FIXTURE = _FIX / "v1_CUUR0000SA0.json"
_V1_PATH = f"/publicAPI/v1/timeseries/data/{CPI}"


def _fixture_points() -> list:
    with open(_V1_FIXTURE, encoding="utf-8") as fh:
        payload = json.load(fh)
    rows = payload["Results"]["series"][0]["data"]
    return parse_points(rows)


def _apply_demo_label(series) -> None:
    """v1 has no catalog title; give the demo a readable label for /watchlists/.

    Fixture observations are tagged meta.example so pages can badge them.
    """
    changed = False
    if series.title in ("", CPI):
        series.title = DEMO_TITLE
        series.units = series.units or "index"
        series.frequency = series.frequency or "Monthly"
        changed = True
    if mark_example_meta(series, note="BLS demo fixture values. Not a live reading."):
        changed = True
    if changed:
        db.session.commit()


def ensure_bls_cpi_demo(*, commit: bool = False):
    """Ensure Series bls:CUUR0000SA0 and its observations exist, offline from fixtures.

    Returns the Series (existing or newly created). Does not commit unless commit=True
    (flask seed commits once at the end; add_series/refresh_series commit on their own).
    """
    from platform_app.core.models import Series

    existing = db.session.execute(
        db.select(Series).filter_by(source="bls", external_id=CPI)).scalar()
    if existing is not None and latest_date(existing.id) is not None:
        _apply_demo_label(existing)
        return existing

    if not _V1_FIXTURE.is_file():
        raise FileNotFoundError(f"BLS demo fixture missing: {_V1_FIXTURE}")

    # Release any open write lock (e.g. ensure_fake_series commit=False) before the
    # connector budget connection writes; SQLite rejects the overlapping write.
    db.session.commit()
    app = current_app._get_current_object()
    prev_transport = app.extensions.get("connector_transport")
    prev_sleep = app.extensions.get("connector_sleep")
    prev_key = app.config.get("BLS_API_KEY")
    fake = FakeTransport()
    # One route with no params filter matches metadata and year-windowed observation fetches.
    fake.add(_V1_PATH, json_file=str(_V1_FIXTURE))
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep
    # Demo always uses the recorded v1 responses (no registrationkey).
    app.config["BLS_API_KEY"] = None
    try:
        s, _created, _note = add_series("bls", CPI)
        if latest_date(s.id) is None:
            # Plant one recent point so refresh uses the lookback window (one request for
            # 2024-2026) instead of walking every decade back to 1913 on FakeTransport.
            points = _fixture_points()
            plant = next((p for p in reversed(points) if p.date >= date(2026, 1, 1)), points[-1])
            upsert_observations(s.id, [(plant.date, plant.value)], commit=True)
            run = refresh_series(s, trigger="demo_seed")
            if run.status != "ok":
                raise RuntimeError(f"BLS demo refresh failed: {run.status} {run.error}")
            # If the year window somehow returned nothing, fall back to the full fixture.
            if latest_date(s.id) is None or run.rows_upserted == 0:
                upsert_observations(s.id, [(p.date, p.value) for p in points], commit=True)
        # After refresh: a successful fetch clears meta.example. Put it back so the
        # demo fixture stays example data until a real refresh-sources run.
        _apply_demo_label(s)
        if commit:
            db.session.commit()
        return s
    finally:
        app.config["BLS_API_KEY"] = prev_key
        if prev_transport is None:
            app.extensions.pop("connector_transport", None)
        else:
            app.extensions["connector_transport"] = prev_transport
        if prev_sleep is None:
            app.extensions.pop("connector_sleep", None)
        else:
            app.extensions["connector_sleep"] = prev_sleep
