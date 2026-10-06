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
    nav=[NavItem("Commodities", "commodities.home", login_required=True)],
    home_endpoint="commodities.home",
    order=110,
    table_prefix="cmd_",
)

# (name, category, unit, series_source, series_key, watching, fake_external_id, alert_above, alert_below)
EXAMPLES = [
    ("Example Wheat (fake)", "grains", "bushel", "fake", "FAKE-WHEAT-DEMO", True, "FAKE-WHEAT-DEMO", 8.0, 5.0),
    ("Example Crude Oil (fake)", "energy", "barrel", "fake", "FAKE-CRUDE-DEMO", True, "FAKE-CRUDE-DEMO", 90.0, 60.0),
    ("Example Butter (fake)", "dairy", "lb", None, None, True, None, None, None),
    ("Example Copper (fake)", "metals", "lb", "FRED", "FAKE-COPPER", False, None, None, None),
]


def seed():
    """Called by `flask seed` when the app is enabled: example watchlist rows in the default
    workspace, only if it has none yet (idempotent). Links wheat/crude to fake demo series."""
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.core.data.fake_seed import fake_series_by_key
    from platform_app.core.extensions import db
    from platform_app.core.workspaces import ensure_default_workspace

    ws = ensure_default_workspace()
    if db.session.execute(db.select(Commodity.id).filter_by(workspace_id=ws.id).limit(1)).first():
        return
    fake = fake_series_by_key()
    for name, category, unit, source, key, watching, fake_id, above, below in EXAMPLES:
        series_id = fake[fake_id].id if fake_id and fake_id in fake else None
        db.session.add(Commodity(
            workspace_id=ws.id, name=name, category=category, unit=unit,
            series_source=source, series_key=key, series_id=series_id, watching=watching,
            alert_above=above, alert_below=below,
            notes="Fake example row from flask seed. Replace with real data."))
