"""Commodities Tracker (commodities app).

Watch commodity prices that matter: grains, energy, metals and bakery inputs. The first table is
the workspace's commodity watchlist (cmd_commodities); price series arrive with the Phase 2
connectors (FRED, EIA, USDA NASS, World Bank Pink Sheet). See README.md.
"""
from platform_app.core.manifest import AppManifest, NavItem

APP = AppManifest(
    name="commodities",
    title="Commodities Tracker",
    description="Watch commodity prices that matter: grains, energy, metals and bakery inputs.",
    nav=[
        NavItem("Commodities", "commodities.home", login_required=True),
        NavItem("Bakery basket", "commodities.basket", login_required=True),
        NavItem("Suppliers", "commodities_desk.suppliers", login_required=True),
        NavItem("Procurement", "commodities_desk.procurement", login_required=True),
        NavItem("Weekly movers", "commodities.weekly", login_required=True),
    ],
    home_endpoint="commodities.home",
    order=110,
    table_prefix="cmd_",
)

# Category filter for the bakery-input basket page (not a cost-share index).
BAKERY_BASKET_CATEGORIES = frozenset({
    "grains", "dairy", "energy", "sweeteners", "oils", "proteins",
})

# (name, category, unit, series_source, series_key, watching, fake_external_id, alert_above, alert_below)
EXAMPLES = [
    ("Example Wheat (fake)", "grains", "bushel", "fake", "FAKE-WHEAT-DEMO", True, "FAKE-WHEAT-DEMO", 8.0, 5.0),
    ("Example Corn (fake)", "grains", "bushel", "fake", "FAKE-CORN-DEMO", True, "FAKE-CORN-DEMO", 6.0, 3.5),
    ("Example Soybeans (fake)", "oils", "bushel", "fake", "FAKE-SOY-DEMO", True, "FAKE-SOY-DEMO", 15.0, 10.0),
    ("Example Flour (fake)", "grains", "cwt", "fake", "FAKE-FLOUR-DEMO", True, "FAKE-FLOUR-DEMO", 22.0, 14.0),
    ("Example Butter (fake)", "dairy", "lb", "fake", "FAKE-BUTTER-DEMO", True, "FAKE-BUTTER-DEMO", 3.5, 2.0),
    ("Example Milk (fake)", "dairy", "cwt", "fake", "FAKE-MILK-DEMO", True, "FAKE-MILK-DEMO", 22.0, 15.0),
    ("Example Eggs (fake)", "proteins", "dozen", "fake", "FAKE-EGGS-DEMO", True, "FAKE-EGGS-DEMO", 3.0, 1.5),
    ("Example Sugar (fake)", "sweeteners", "lb", "fake", "FAKE-SUGAR-DEMO", True, "FAKE-SUGAR-DEMO", 0.30, 0.15),
    ("Example Cocoa (fake)", "sweeteners", "ton", "fake", "FAKE-COCOA-DEMO", True, "FAKE-COCOA-DEMO", 4000.0, 2500.0),
    ("Example Natural Gas (fake)", "energy", "MMBtu", "fake", "FAKE-NATGAS-DEMO", True, "FAKE-NATGAS-DEMO", 5.0, 2.0),
    ("Example Diesel (fake)", "energy", "gal", "fake", "FAKE-DIESEL-DEMO", True, "FAKE-DIESEL-DEMO", 5.0, 2.5),
    ("Example Crude Oil (fake)", "energy", "barrel", "fake", "FAKE-CRUDE-DEMO", True, "FAKE-CRUDE-DEMO", 90.0, 60.0),
    ("Example Copper (fake)", "metals", "lb", "FRED", "FAKE-COPPER", False, None, None, None),
    ("Example Aluminum (fake)", "metals", "lb", None, None, False, None, None, None),
    ("Example Coffee (fake)", "softs", "lb", None, None, False, None, None, None),
    ("Example Cotton (fake)", "softs", "lb", None, None, False, None, None, None),
    ("Example Lumber (fake)", "softs", "mbf", None, None, False, None, None, None),
    ("Example Palm Oil (fake)", "oils", "ton", None, None, False, None, None, None),
    ("Example Canola (fake)", "oils", "ton", None, None, False, None, None, None),
    ("Example Yeast (fake)", "bakery", "lb", None, None, True, None, None, None),
    ("Example Salt (fake)", "bakery", "lb", None, None, False, None, None, None),
    ("Example Rice (fake)", "grains", "cwt", None, None, True, None, None, None),
]


def starter_data(workspace=None):
    """Called by `flask starter-data`: real content only, safe in production. See starter.py.
    `workspace`: where the rows go (default: the default workspace)."""
    from platform_app.apps.commodities.starter import load
    return load(workspace)


def seed():
    """Called by `flask seed` when the app is enabled: example watchlist rows in the default
    workspace. Adds any missing EXAMPLE names (idempotent by name). Links known fake series."""
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.core.data.fake_seed import ensure_fake_series, fake_series_by_key
    from platform_app.core.extensions import db
    from platform_app.core.workspaces import ensure_default_workspace

    ensure_fake_series(commit=False)
    ws = ensure_default_workspace()
    fake = fake_series_by_key()
    existing = {
        n for (n,) in db.session.execute(
            db.select(Commodity.name).filter_by(workspace_id=ws.id)).all()
    }
    for name, category, unit, source, key, watching, fake_id, above, below in EXAMPLES:
        if name in existing:
            continue
        series_id = fake[fake_id].id if fake_id and fake_id in fake else None
        db.session.add(Commodity(
            workspace_id=ws.id, name=name, category=category, unit=unit,
            series_source=source, series_key=key, series_id=series_id, watching=watching,
            alert_above=above, alert_below=below,
            notes="Fake example row from flask seed. Replace with real data."))

    from platform_app.apps.commodities.sources import ensure_catalog_series, link_commodity_source_keys
    ensure_catalog_series(with_schedules=True, enabled=False, commit=False)   # paused: no live fetch
    link_commodity_source_keys(commit=False)
    _seed_sourflour(ws)
    from platform_app.apps.commodities.demo_procurement import seed_procurement
    seed_procurement(ws)


def home_summary(user):
    """Card for /home. Imported lazily so package load does not pull the card module."""
    from platform_app.apps.commodities.home_card import build_home_card
    return build_home_card(user)


def _seed_sourflour(ws):
    """Default SourFlour weights, only when the workspace has no recipe line yet."""
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.apps.commodities.models.recipe_line import RECIPE_NAME, RecipeLine
    from platform_app.core.extensions import db

    if db.session.execute(db.select(RecipeLine.id).filter_by(workspace_id=ws.id).limit(1)).first():
        return
    db.session.flush()
    commodities = db.session.execute(
        db.select(Commodity).filter_by(workspace_id=ws.id)).scalars().all()
    defaults = (("Flour", 10.0), ("Butter", 4.0), ("Sugar", 2.0), ("Eggs", 2.0))
    note = "Fake recipe line for test and demo. Not a basket weight."
    for ingredient, weight in defaults:
        match = next((row for row in commodities if ingredient.lower() in (row.name or "").lower()), None)
        db.session.add(RecipeLine(
            workspace_id=ws.id, recipe_name=RECIPE_NAME, ingredient_name=ingredient,
            commodity_id=match.id if match else None, weight=weight, notes=note))
