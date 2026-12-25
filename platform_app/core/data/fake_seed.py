"""Dev-only fake series with synthetic observations so charts render without a FRED key.

Idempotent: looks up by (source, external_id). Never calls the network. Labels are obvious
fakes so nobody mistakes them for real data.
"""
from datetime import date, timedelta
import math

from platform_app.core.data.observations import upsert_observations
from platform_app.core.example import mark_example_meta
from platform_app.core.extensions import db

FAKE_SOURCE = "fake"

# (external_id, title, units, frequency, base, amplitude, days)
FAKE_SERIES = (
    ("FAKE-WHEAT-DEMO", "Example Wheat Price (fake demo series)", "USD/bushel", "daily", 6.5, 0.8, 400),
    ("FAKE-CRUDE-DEMO", "Example Crude Oil (fake demo series)", "USD/barrel", "daily", 75.0, 5.0, 400),
    ("FAKE-SPY-DEMO", "Example Equity Index (fake demo series)", "index", "daily", 100.0, 8.0, 400),
    ("FAKE-BOND-DEMO", "Example Bond Fund (fake demo series)", "USD", "daily", 40.0, 1.5, 400),
    ("FAKE-ENERGY-DEMO", "Example Energy Stock (fake demo series)", "USD", "daily", 80.0, 6.0, 400),
    # Month-2 bakery-input and related demo series (offline fixtures / fake source)
    ("FAKE-BUTTER-DEMO", "Example Butter (fake demo series)", "USD/lb", "daily", 2.8, 0.25, 400),
    ("FAKE-NATGAS-DEMO", "Example Natural Gas (fake demo series)", "USD/MMBtu", "daily", 3.2, 0.4, 400),
    ("FAKE-SUGAR-DEMO", "Example Sugar (fake demo series)", "USD/lb", "daily", 0.22, 0.03, 400),
    ("FAKE-CORN-DEMO", "Example Corn (fake demo series)", "USD/bushel", "daily", 4.5, 0.5, 400),
    ("FAKE-SOY-DEMO", "Example Soybeans (fake demo series)", "USD/bushel", "daily", 12.0, 1.0, 400),
    ("FAKE-FLOUR-DEMO", "Example Flour (fake demo series)", "USD/cwt", "daily", 18.0, 1.2, 400),
    ("FAKE-EGGS-DEMO", "Example Eggs (fake demo series)", "USD/dozen", "daily", 2.1, 0.3, 400),
    ("FAKE-MILK-DEMO", "Example Milk (fake demo series)", "USD/cwt", "daily", 18.5, 1.0, 400),
    ("FAKE-DIESEL-DEMO", "Example Diesel (fake demo series)", "USD/gal", "daily", 3.8, 0.35, 400),
    ("FAKE-COCOA-DEMO", "Example Cocoa (fake demo series)", "USD/ton", "daily", 3200.0, 200.0, 400),
    ("FAKE-MXN-DEMO", "Example USD/MXN (fake demo series)", "MXN per USD", "daily", 18.0, 0.6, 400),
    ("FAKE-BTC-DEMO", "Example Bitcoin (fake demo series)", "USD", "daily", 42000.0, 2500.0, 400),
)


def ensure_fake_series(*, commit: bool = False) -> list:
    """Create clearly labeled fake series and synthetic observations if missing.

    Returns the Series rows (existing or newly created). Does not commit unless commit=True
    (flask seed commits once at the end).
    """
    from platform_app.core.models import Series

    out = []
    today = date.today()
    for external_id, title, units, frequency, base, amplitude, days in FAKE_SERIES:
        s = db.session.execute(
            db.select(Series).filter_by(source=FAKE_SOURCE, external_id=external_id)).scalar()
        if s is None:
            s = Series(source=FAKE_SOURCE, external_id=external_id, title=title, units=units,
                       frequency=frequency, meta={"fake": True, "example": True,
                                                  "note": "Synthetic demo series"})
            db.session.add(s)
            db.session.flush()
        else:
            meta = dict(s.meta or {})
            if not meta.get("fake"):
                meta["fake"] = True
                s.meta = meta
            mark_example_meta(s, note="Synthetic demo series")
        # Always upsert observations so a partial seed still fills the chart
        points = []
        for i in range(days):
            d = today - timedelta(days=days - 1 - i)
            # Gentle sine wave with a mild upward drift; deterministic, no RNG
            value = base + amplitude * math.sin(i / 7.0) + (i * 0.01)
            points.append((d, round(value, 4)))
        upsert_observations(s.id, points, commit=False)
        out.append(s)
    if commit:
        db.session.commit()
    return out


def fake_series_by_key() -> dict:
    """Map external_id -> Series for linking app seeds (empty if none exist yet)."""
    from platform_app.core.models import Series
    rows = db.session.execute(db.select(Series).filter_by(source=FAKE_SOURCE)).scalars().all()
    return {s.external_id: s for s in rows}
