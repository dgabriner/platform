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

# (name, category, unit, series_source, series_key, watching): obviously fake placeholders
EXAMPLES = [
    ("Example Wheat (fake)", "grains", "bushel", "FRED", "FAKE-WHEAT", True),
    ("Example Crude Oil (fake)", "energy", "barrel", "EIA", "FAKE-CRUDE", True),
    ("Example Butter (fake)", "dairy", "lb", None, None, True),
    ("Example Copper (fake)", "metals", "lb", "FRED", "FAKE-COPPER", False),
]


def seed():
    """Called by `flask seed` when the app is enabled: example watchlist rows in the default
    workspace, only if it has none yet (idempotent)."""
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.core.extensions import db
    from platform_app.core.workspaces import ensure_default_workspace

    ws = ensure_default_workspace()
    if db.session.execute(db.select(Commodity.id).filter_by(workspace_id=ws.id).limit(1)).first():
        return
    for name, category, unit, source, key, watching in EXAMPLES:
        db.session.add(Commodity(workspace_id=ws.id, name=name, category=category, unit=unit,
                                 series_source=source, series_key=key, watching=watching,
                                 notes="Fake example row from flask seed. Replace with real data."))
