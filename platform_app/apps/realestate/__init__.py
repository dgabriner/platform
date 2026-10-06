"""Real Estate Watch (realestate app).

Watch and plan land and property. The shell has one workspace-scoped table, watched properties
(re_properties), with price, acreage and location as plain columns. PostGIS parcels, overlays and
the Real Estate bot's Google Sheet sync come later. See README.md.
"""
from platform_app.core.manifest import AppManifest, NavItem

APP = AppManifest(
    name="realestate",
    title="Real Estate Watch",
    description="Watch and plan land and property: a shortlist with price, acreage and location.",
    nav=[NavItem("Real Estate", "realestate.home", login_required=True)],
    home_endpoint="realestate.home",
    order=130,
    table_prefix="re_",
)

STATUSES = ("new", "watching", "visited", "passed")
# (name, status, address, county, price, acreage, lat, lon, down_pct, rate, term)
EXAMPLES = [
    ("Example Oak Hollow parcel (fake)", "watching", "100 Example Road (fake)", "Example County",
     450000.0, 20.0, 38.50, -122.20, 20.0, 6.5, 30),
    ("Example Creekside acreage (fake)", "new", "200 Sample Lane (fake)", "Example County",
     325000.0, 12.5, 39.10, -121.60, 25.0, 6.25, 30),
    ("Example Ridge Top lot (fake)", "passed", "300 Placeholder Way (fake)", "Sample County",
     199000.0, 5.0, 38.90, -120.80, 20.0, 7.0, 15),
]


def seed():
    """Called by `flask seed` when the app is enabled: example watched properties in the default
    workspace, only if it has none yet (idempotent). Includes deal calculator fields."""
    from platform_app.apps.realestate.models.property import Property
    from platform_app.core.extensions import db
    from platform_app.core.workspaces import ensure_default_workspace

    ws = ensure_default_workspace()
    if db.session.execute(db.select(Property.id).filter_by(workspace_id=ws.id).limit(1)).first():
        return
    for name, status, address, county, price, acres, lat, lon, down, rate, term in EXAMPLES:
        db.session.add(Property(
            workspace_id=ws.id, name=name, status=status, address=address, county=county,
            state="CA", price=price, acreage=acres, latitude=lat, longitude=lon,
            listing_url="https://example.com/fake-listing",
            down_payment_pct=down, loan_rate_pct=rate, loan_term_years=term,
            notes="Fake example row from flask seed. Replace with real data."))
