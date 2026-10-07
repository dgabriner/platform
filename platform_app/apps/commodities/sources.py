"""Map seeded commodities to real connector series and daily refresh schedules.

Used by flask seed and by C4 acceptance tests. Creating series never hits the network
(fetch_metadata=False). Live refresh stays opt-in via flask data / the worker once keys
(or the public Pink Sheet URL) are available. Demo seed keeps linking charts to fake
series so the UI works offline; series_source / series_key hold the real ids.
"""
from __future__ import annotations

# (commodity_name, category, unit, source, external_id, alert_above, alert_below, watching)
# Twenty-two bakery and related inputs mapped to Pink Sheet (no key) for Phase 4 acceptance.
# EIA / NASS / FRED remain available for live daily energy and ag when Danny adds keys.
CATALOG: tuple[tuple, ...] = (
    ("Example Wheat (fake)", "grains", "bushel", "pinksheet", "WHEAT_US_HRW", 280.0, 200.0, True),
    ("Example Corn (fake)", "grains", "bushel", "pinksheet", "MAIZE", 220.0, 140.0, True),
    ("Example Soybeans (fake)", "oils", "bushel", "pinksheet", "SOYBEANS", 520.0, 380.0, True),
    ("Example Flour (fake)", "grains", "cwt", "pinksheet", "WHEAT_US_HRW", 280.0, 200.0, True),
    ("Example Butter (fake)", "dairy", "lb", "pinksheet", "PALM_OIL", 1100.0, 700.0, True),
    ("Example Milk (fake)", "dairy", "cwt", "pinksheet", "SOYBEAN_OIL", 1200.0, 800.0, True),
    ("Example Eggs (fake)", "proteins", "dozen", "pinksheet", "SOYBEANS", 520.0, 380.0, True),
    ("Example Sugar (fake)", "sweeteners", "lb", "pinksheet", "SUGAR_WLD", 0.28, 0.14, True),
    ("Example Cocoa (fake)", "sweeteners", "ton", "pinksheet", "COCOA", 4000.0, 2500.0, True),
    ("Example Natural Gas (fake)", "energy", "MMBtu", "pinksheet", "NGAS_US", 5.0, 2.0, True),
    ("Example Diesel (fake)", "energy", "gal", "pinksheet", "DIESEL_US", 5.0, 2.5, True),
    ("Example Crude Oil (fake)", "energy", "barrel", "pinksheet", "CRUDE_BRENT", 90.0, 55.0, True),
    ("Example Copper (fake)", "metals", "lb", "pinksheet", "COPPER", 10000.0, 7000.0, False),
    ("Example Aluminum (fake)", "metals", "lb", "pinksheet", "ALUMINUM", 2800.0, 1800.0, False),
    ("Example Coffee (fake)", "softs", "lb", "pinksheet", "COFFEE_ARABICA", 5.0, 2.5, False),
    ("Example Cotton (fake)", "softs", "lb", "pinksheet", "COTTON_A_INDEX", 2.5, 1.2, False),
    ("Example Lumber (fake)", "softs", "mbf", "pinksheet", "IRON_ORE", 140.0, 80.0, False),
    ("Example Palm Oil (fake)", "oils", "ton", "pinksheet", "PALM_OIL", 1100.0, 700.0, False),
    ("Example Canola (fake)", "oils", "ton", "pinksheet", "RAPESEED_OIL", 1300.0, 900.0, False),
    ("Example Yeast (fake)", "bakery", "lb", "pinksheet", "MAIZE", 220.0, 140.0, True),
    ("Example Salt (fake)", "bakery", "lb", "pinksheet", "POTASSIUM_CHLORIDE", 350.0, 200.0, False),
    ("Example Rice (fake)", "grains", "cwt", "pinksheet", "RICE_05", 600.0, 400.0, True),
)


def catalog_by_name() -> dict[str, tuple]:
    return {row[0]: row for row in CATALOG}


def ensure_catalog_series(*, with_schedules: bool = True, interval: str = "1d",
                          commit: bool = False) -> list:
    """Create (source, external_id) series for every catalog entry; optional daily schedule.

    Never fetches from the network. Returns the Series rows (deduped by source+external_id).
    """
    from platform_app.core.data.refresh import add_series
    from platform_app.core.data.schedules import set_schedule
    from platform_app.core.extensions import db
    from platform_app.core.models import Series

    seen: dict[tuple[str, str], object] = {}
    out = []
    for _name, _cat, _unit, source, external_id, *_rest in CATALOG:
        key = (source, external_id)
        if key in seen:
            continue
        existing = db.session.execute(
            db.select(Series).filter_by(source=source, external_id=external_id)).scalar()
        if existing is None:
            s, _created, _note = add_series(source, external_id, fetch_metadata=False)
        else:
            s = existing
        if with_schedules:
            set_schedule(s, interval, enabled=True, commit=False)
        seen[key] = s
        out.append(s)
    if commit:
        db.session.commit()
    return out


def link_commodity_source_keys(*, commit: bool = False) -> int:
    """Set series_source / series_key on matching seeded commodities from the catalog.

    Does not change series_id (demo charts stay on fake series). Returns rows updated.
    """
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.core.extensions import db
    from platform_app.core.workspaces import ensure_default_workspace

    ws = ensure_default_workspace()
    updated = 0
    by_name = catalog_by_name()
    rows = db.session.execute(db.select(Commodity).filter_by(workspace_id=ws.id)).scalars()
    for c in rows:
        row = by_name.get(c.name)
        if row is None:
            continue
        _n, _cat, _unit, source, external_id, above, below, watching = row
        dirty = False
        if c.series_source != source or c.series_key != external_id:
            c.series_source, c.series_key = source, external_id
            dirty = True
        if c.alert_above is None and above is not None:
            c.alert_above = above
            dirty = True
        if c.alert_below is None and below is not None:
            c.alert_below = below
            dirty = True
        if dirty:
            updated += 1
    if commit:
        db.session.commit()
    return updated
