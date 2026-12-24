"""Map seeded commodities to real connector series and daily refresh schedules.

Used by flask seed and by C4 acceptance tests. Creating series never hits the network
(fetch_metadata=False), and seeded schedules start paused: live refresh is opt-in with
`flask data schedule <source:id> --resume` (or `flask data refresh`). Demo seed keeps linking charts to fake
series so the UI works offline; series_source / series_key hold the real ids.
"""
from __future__ import annotations

# (commodity_name, category, unit, source, external_id, alert_above, alert_below, watching)
# Twenty-two bakery and related inputs mapped to Pink Sheet (no key) for Phase 4 acceptance.
# `unit` and the thresholds are on the Pink Sheet series' own scale (unit is the part after
# "USD/" in pinksheet.SERIES), so a threshold means the same thing as the series it watches.
# EIA / NASS / FRED remain available for live daily energy and ag when Danny adds keys.
CATALOG: tuple[tuple, ...] = (
    ("Example Wheat (fake)", "grains", "mt", "pinksheet", "WHEAT_US_HRW", 280.0, 200.0, True),
    ("Example Corn (fake)", "grains", "mt", "pinksheet", "MAIZE", 220.0, 140.0, True),
    ("Example Soybeans (fake)", "oils", "mt", "pinksheet", "SOYBEANS", 520.0, 380.0, True),
    ("Example Flour (fake)", "grains", "mt", "pinksheet", "WHEAT_US_HRW", 280.0, 200.0, True),
    ("Example Butter (fake)", "dairy", "mt", "pinksheet", "PALM_OIL", 1100.0, 700.0, True),
    ("Example Milk (fake)", "dairy", "mt", "pinksheet", "SOYBEAN_OIL", 1200.0, 800.0, True),
    ("Example Eggs (fake)", "proteins", "mt", "pinksheet", "SOYBEANS", 520.0, 380.0, True),
    ("Example Sugar (fake)", "sweeteners", "kg", "pinksheet", "SUGAR_WLD", 0.28, 0.14, True),
    ("Example Cocoa (fake)", "sweeteners", "kg", "pinksheet", "COCOA", 12.0, 5.0, True),
    ("Example Natural Gas (fake)", "energy", "mmbtu", "pinksheet", "NGAS_US", 5.0, 2.0, True),
    ("Example Diesel (fake)", "energy", "gal", "pinksheet", "DIESEL_US", 5.0, 2.5, True),
    ("Example Crude Oil (fake)", "energy", "bbl", "pinksheet", "CRUDE_BRENT", 90.0, 55.0, True),
    ("Example Copper (fake)", "metals", "mt", "pinksheet", "COPPER", 11000.0, 7500.0, False),
    ("Example Aluminum (fake)", "metals", "mt", "pinksheet", "ALUMINUM", 2800.0, 1800.0, False),
    ("Example Coffee (fake)", "softs", "kg", "pinksheet", "COFFEE_ARABICA", 5.0, 2.5, False),
    ("Example Cotton (fake)", "softs", "kg", "pinksheet", "COTTON_A_INDEX", 2.5, 1.2, False),
    ("Example Lumber (fake)", "softs", "dmtu", "pinksheet", "IRON_ORE", 140.0, 80.0, False),
    ("Example Palm Oil (fake)", "oils", "mt", "pinksheet", "PALM_OIL", 1100.0, 700.0, False),
    ("Example Canola (fake)", "oils", "mt", "pinksheet", "RAPESEED_OIL", 1300.0, 900.0, False),
    ("Example Yeast (fake)", "bakery", "mt", "pinksheet", "MAIZE", 220.0, 140.0, True),
    ("Example Salt (fake)", "bakery", "mt", "pinksheet", "POTASSIUM_CHLORIDE", 350.0, 200.0, False),
    ("Example Rice (fake)", "grains", "mt", "pinksheet", "RICE_05", 600.0, 400.0, True),
)


# PLACEHOLDER mappings: the Pink Sheet has no series for these inputs, so the catalog points at
# a loosely related series only to exercise refresh and alerts. Do not read their prices as the
# input's price. Replace with a real source (USDA NASS, BLS, EIA) when one is wired up.
PLACEHOLDER_PROXIES: dict[str, str] = {
    "Example Flour (fake)": "wheat price (an input to flour, not flour itself)",
    "Example Butter (fake)": "palm oil (no butter series in the Pink Sheet; dairy belongs to USDA)",
    "Example Milk (fake)": "soybean oil (no milk series in the Pink Sheet; dairy belongs to USDA)",
    "Example Eggs (fake)": "soybeans (feed proxy; eggs belong to USDA or BLS)",
    "Example Diesel (fake)": "DIESEL_US, which is fixture only and not in the live workbook (diesel belongs to EIA)",
    "Example Lumber (fake)": "iron ore (unrelated; lumber needs another source)",
    "Example Yeast (fake)": "maize (unrelated; no yeast price series)",
    "Example Salt (fake)": "potassium chloride (fertilizer, not table salt)",
}


def placeholder_note(name: str) -> str | None:
    """Why this commodity's catalog source is only a placeholder, or None if it is a real match."""
    return PLACEHOLDER_PROXIES.get(name)


# Authentic candidate series. BLS ids are US city average retail prices, not wholesale invoices.
# Pink Sheet fertilizer ids are real wholesale benchmarks already in pinksheet.SERIES.
AUTHENTIC_SOURCES: dict[str, dict] = {
    "Example Flour (fake)": {
        "source": "bls", "external_id": "APU0000701111", "basis": "retail",
        "unit": "lb", "frequency": "monthly",
        "note": "BLS average price, flour white all purpose, US city average. Retail, not bakery wholesale.",
    },
    "Example Butter (fake)": {
        "source": "bls", "external_id": "APU0000FS1101", "basis": "retail",
        "unit": "lb", "frequency": "monthly",
        "note": "BLS average price, butter stick, US city average. Retail, not foodservice wholesale.",
    },
    "Example Milk (fake)": {
        "source": "bls", "external_id": "APU0000709112", "basis": "retail",
        "unit": "gal", "frequency": "monthly",
        "note": "BLS average price, whole milk per gallon. Retail, not farm or processor price.",
    },
    "Example Eggs (fake)": {
        "source": "bls", "external_id": "APU0000708111", "basis": "retail",
        "unit": "dozen", "frequency": "monthly",
        "note": "BLS average price, grade A large eggs per dozen. Retail carton price.",
    },
    "Example Diesel (fake)": {
        "source": "eia", "external_id": "PET.EMD_EPD2D_PTE_NUS_DPG.W", "basis": "retail",
        "unit": "gal", "frequency": "weekly",
        "note": "EIA weekly US No 2 diesel retail. Needs EIA_API_KEY. Not a wholesale rack price.",
    },
}


# Production starter rows with verified ids. Observations are not seeded here.
STARTER_AUTHENTIC = (
    ("Flour, retail US city average", "grains", "lb", "bls", "APU0000701111",
     "BLS APU0000701111 retail flour. Not bakery wholesale."),
    ("Butter, retail US city average", "dairy", "lb", "bls", "APU0000FS1101",
     "BLS APU0000FS1101 retail butter. Not foodservice wholesale."),
    ("Milk, retail US city average", "dairy", "gal", "bls", "APU0000709112",
     "BLS APU0000709112 retail whole milk per gallon."),
    ("Eggs, retail US city average", "proteins", "dozen", "bls", "APU0000708111",
     "BLS APU0000708111 retail large eggs per dozen."),
    ("Sugar, retail US city average", "sweeteners", "lb", "bls", "APU0000715211",
     "BLS APU0000715211 retail sugar. Not ICE futures."),
    ("Coffee, retail US city average", "softs", "lb", "bls", "APU0000717311",
     "BLS APU0000717311 retail ground coffee. Not green coffee futures."),
    ("Electricity, retail US city average", "energy", "kwh", "bls", "APU000072610",
     "BLS APU000072610 electricity per kWh. Retail, not wholesale power."),
    ("DAP fertilizer", "fertilizer", "mt", "pinksheet", "DAP",
     "World Bank Pink Sheet DAP, wholesale."),
    ("Urea, E. Europe bulk", "fertilizer", "mt", "pinksheet", "UREA_EE_BULK",
     "World Bank Pink Sheet urea, wholesale."),
)


def catalog_by_name() -> dict[str, tuple]:
    return {row[0]: row for row in CATALOG}


def ensure_catalog_series(*, with_schedules: bool = True, interval: str = "1d",
                          enabled: bool = False, commit: bool = False) -> list:
    """Create (source, external_id) series for every catalog entry, plus a daily schedule.

    Schedules are created DISABLED by default, so `flask seed` never starts live refreshes
    (CONNECTOR_ALLOW_NETWORK defaults to false). An existing schedule is left
    as it is, so an operator who resumed one keeps it. Turn one on with
    `flask data schedule pinksheet:COCOA --resume`. Never fetches from the network.
    Returns the Series rows (deduped by source+external_id).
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
        if with_schedules and s.schedule is None:
            set_schedule(s, interval, enabled=enabled, commit=False)
        seen[key] = s
        out.append(s)
    if commit:
        db.session.commit()
    return out


def link_commodity_source_keys(*, commit: bool = False) -> int:
    """Set series_source / series_key on matching seeded commodities from the catalog.

    Rows already charted on a fake demo series (series_id set) keep their unit and thresholds,
    which are on that fake series' scale. Rows with no series yet also take the catalog unit
    and thresholds (Pink Sheet scale) when their thresholds are unset, so unit and threshold
    always describe the same series. series_id is never changed. Returns rows updated.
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
        _n, _cat, unit, source, external_id, above, below, _watching = row
        dirty = False
        if c.series_source != source or c.series_key != external_id:
            c.series_source, c.series_key = source, external_id
            dirty = True
        if c.series_id is None and c.alert_above is None and c.alert_below is None:
            c.unit, c.alert_above, c.alert_below = unit, above, below
            dirty = True
        if dirty:
            updated += 1
    if commit:
        db.session.commit()
    return updated
