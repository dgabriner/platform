"""Commodities starter watchlist for production: real names and real public series ids.

Every (source, external_id) below already appears in this repo's connectors or fixtures (see
docs/specs/p0-starter-data.md). Inputs with no verifiable id here (flour, butter, milk, eggs,
diesel, electricity, yeast, salt) are left out rather than guessed. Series are definitions
only (no fetch, no observations, no schedule); thresholds are left for Danny to set.
"""
from platform_app.core.extensions import db
from platform_app.core.starter import STARTER_LABEL, check_clean, label_series

USDA_CORN = "commodity_desc=CORN&statisticcat_desc=PRICE RECEIVED&agg_level_desc=NATIONAL&freq_desc=MONTHLY"

# (name, category, unit, source, external_id, where the id comes from)
WATCHLIST = (
    ("Wheat, US HRW", "grains", "mt", "pinksheet", "WHEAT_US_HRW", "World Bank Pink Sheet, monthly"),
    ("Maize", "grains", "mt", "pinksheet", "MAIZE", "World Bank Pink Sheet, monthly"),
    ("Corn, US price received", "grains", "bu", "usda", USDA_CORN, "USDA NASS Quick Stats, monthly"),
    ("Rice, Thai 5%", "grains", "mt", "pinksheet", "RICE_05", "World Bank Pink Sheet, monthly"),
    ("Soybeans", "oils", "mt", "pinksheet", "SOYBEANS", "World Bank Pink Sheet, monthly"),
    ("Soybean oil", "oils", "mt", "pinksheet", "SOYBEAN_OIL", "World Bank Pink Sheet, monthly"),
    ("Palm oil", "oils", "mt", "pinksheet", "PALM_OIL", "World Bank Pink Sheet, monthly"),
    ("Rapeseed oil", "oils", "mt", "pinksheet", "RAPESEED_OIL", "World Bank Pink Sheet, monthly"),
    ("Sugar, world", "sweeteners", "kg", "pinksheet", "SUGAR_WLD", "World Bank Pink Sheet, monthly"),
    ("Cocoa", "sweeteners", "kg", "pinksheet", "COCOA", "World Bank Pink Sheet, monthly"),
    ("Coffee, Arabica", "softs", "kg", "pinksheet", "COFFEE_ARABICA", "World Bank Pink Sheet, monthly"),
    ("Natural gas, US", "energy", "mmbtu", "pinksheet", "NGAS_US", "World Bank Pink Sheet, monthly"),
    ("Henry Hub natural gas spot", "energy", "mmbtu", "fred", "DHHNGSP", "FRED, daily"),
    ("Crude oil, Brent", "energy", "bbl", "pinksheet", "CRUDE_BRENT", "World Bank Pink Sheet, monthly"),
    ("Crude oil, Brent daily", "energy", "bbl", "fred", "DCOILBRENTEU", "FRED, daily"),
    ("Crude oil, WTI", "energy", "bbl", "pinksheet", "CRUDE_WTI", "World Bank Pink Sheet, monthly"),
    ("Crude oil, WTI daily", "energy", "bbl", "fred", "DCOILWTICO", "FRED, daily"),
    ("Gasoline, US regular retail", "energy", "gal", "eia", "PET.EMM_EPM0_PTE_NUS_DPG.W", "EIA, weekly"),
)


def watchlist_notes(source_desc: str, source: str, external_id: str) -> str:
    return f"Source: {STARTER_LABEL}. Series: {source}:{external_id} ({source_desc})."


def load(workspace=None) -> dict:
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.core.data.refresh import add_series
    from platform_app.core.models import Series
    from platform_app.core.workspaces import ensure_default_workspace

    check_clean(*(row[0] for row in WATCHLIST), *(row[5] for row in WATCHLIST))
    ws = workspace if workspace is not None else ensure_default_workspace()
    names = {n for (n,) in db.session.execute(
        db.select(Commodity.name).filter_by(workspace_id=ws.id)).all()}
    created = new_series = 0
    for name, category, unit, source, external_id, desc in WATCHLIST:
        series = db.session.execute(
            db.select(Series).filter_by(source=source, external_id=external_id)).scalar()
        if series is None:
            series, _created, _note = add_series(source, external_id, fetch_metadata=False)
            if label_series(series):
                new_series += 1
        if name in names:
            continue
        db.session.add(Commodity(
            workspace_id=ws.id, name=name, category=category, unit=unit, series_source=source,
            series_key=external_id, series_id=series.id, watching=True,
            notes=watchlist_notes(desc, source, external_id)))
        names.add(name)
        created += 1
    db.session.flush()
    return {"commodities": created, "series": new_series}
