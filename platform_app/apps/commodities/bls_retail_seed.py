"""Demo retail average prices copied from recorded BLS fixtures onto fake series.

The authentic BLS ids stay on the commodity as series_source / series_key. Charts use a
fake series so `flask starter-data` can still create clean bls:<id> definitions on the
same database. No network.
"""
from __future__ import annotations

from pathlib import Path

from platform_app.core.connectors.bls import parse_points
from platform_app.core.data.observations import upsert_observations
from platform_app.core.example import mark_example_meta
from platform_app.core.extensions import db
from platform_app.core.numbers import loads_finite

_FIX = Path(__file__).resolve().parent / "fixtures" / "bls"

# (bls_id, fake_external_id, title, units)
RETAIL_SERIES = (
    ("APU0000701111", "FAKE-BLS-FLOUR", "Flour, white, all purpose, per lb (BLS demo fixture)", "USD/lb"),
    ("APU0000FS1101", "FAKE-BLS-BUTTER", "Butter, stick, per lb (BLS demo fixture)", "USD/lb"),
    ("APU0000709112", "FAKE-BLS-MILK", "Milk, fresh, whole, per gal (BLS demo fixture)", "USD/gal"),
    ("APU0000708111", "FAKE-BLS-EGGS", "Eggs, grade A, large, per dozen (BLS demo fixture)", "USD/dozen"),
    ("APU0000715211", "FAKE-BLS-SUGAR", "Sugar, white, per lb (BLS demo fixture)", "USD/lb"),
    ("APU0000717311", "FAKE-BLS-COFFEE", "Coffee, ground roast, per lb (BLS demo fixture)", "USD/lb"),
    ("APU000072610", "FAKE-BLS-POWER", "Electricity per kWh (BLS demo fixture)", "USD/kWh"),
)


def _points(bls_id: str):
    path = _FIX / f"v1_{bls_id}.json"
    if not path.is_file():
        raise FileNotFoundError(f"BLS retail fixture missing: {path}")
    with open(path, encoding="utf-8") as fh:
        payload = loads_finite(fh.read())
    return parse_points(payload["Results"]["series"][0]["data"])


def ensure_bls_retail_demo(*, commit: bool = False) -> list:
    """Create fake demo series keyed by the BLS id and plant fixture observations."""
    from platform_app.core.models import Series

    out = []
    for bls_id, fake_id, title, units in RETAIL_SERIES:
        series = db.session.execute(
            db.select(Series).filter_by(source="fake", external_id=fake_id)).scalar()
        if series is None:
            series = Series(source="fake", external_id=fake_id, title=title, units=units,
                            frequency="Monthly", meta={"fake": True, "example": True,
                                                       "bls_id": bls_id,
                                                       "note": "BLS retail fixture values. Not a live reading."})
            db.session.add(series)
            db.session.flush()
        else:
            series.title = title
            series.units = units
            series.frequency = "Monthly"
            mark_example_meta(series, note="BLS retail fixture values. Not a live reading.")
            meta = dict(series.meta or {})
            meta["bls_id"] = bls_id
            meta["fake"] = True
            series.meta = meta
        upsert_observations(series.id, [(p.date, p.value) for p in _points(bls_id)], commit=False)
        out.append(series)
    if commit:
        db.session.commit()
    return out


def fake_id_for(bls_id: str) -> str:
    for sid, fake_id, _title, _units in RETAIL_SERIES:
        if sid == bls_id:
            return fake_id
    raise KeyError(bls_id)
