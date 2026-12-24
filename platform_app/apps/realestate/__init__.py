"""Real Estate Watch (realestate app).

Watch and plan land and property: watched listings and parcels (re_properties) with price,
acreage and location as plain columns, watch areas (re_watch_areas), a change log
(re_changes), a CSV import of the master tracker sheet, and inbox alerts on price drops, status
changes and new matches in a watch area (C7). Distances are haversine in Python; PostGIS is
optional. See README.md.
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

from platform_app.apps.realestate.pipeline import STATUSES as STATUSES  # noqa: E402
# (name, status, address, county, price, acreage, lat, lon, down_pct, rate, term)
EXAMPLES = [
    ("Example Oak Hollow parcel (fake)", "watching", "100 Example Road (fake)", "Example County",
     450000.0, 20.0, 38.50, -122.20, 20.0, 6.5, 30),
    ("Example Creekside acreage (fake)", "new", "200 Sample Lane (fake)", "Example County",
     325000.0, 12.5, 39.10, -121.60, 25.0, 6.25, 30),
    ("Example Ridge Top lot (fake)", "passed", "300 Placeholder Way (fake)", "Sample County",
     199000.0, 5.0, 38.90, -120.80, 20.0, 7.0, 15),
]

# C7: about 3 hours' drive from San Francisco is roughly 150 miles in a straight line.
EXAMPLE_AREA = dict(name="Example 3 hour ring from SF (fake)", center_lat=37.7749, center_lon=-122.4194,
                    radius_miles=150.0, max_price=500000.0, min_acreage=5.0, enabled=True,
                    notes="Fake example watch area from flask seed. Edit or delete it.")


def seed():
    """Called by `flask seed` when the app is enabled: example watched properties in the default
    workspace, only if it has none yet, and one example watch area, only if it has none yet
    (idempotent). Includes deal calculator fields. The area is added after the properties are
    flushed, so seeding records no alerting watch-area match (a new area never alerts on
    properties that already match it)."""
    from platform_app.apps.realestate.models.property import Property
    from platform_app.apps.realestate.models.watch_area import WatchArea
    from platform_app.core.extensions import db
    from platform_app.core.workspaces import ensure_default_workspace

    ws = ensure_default_workspace()
    if not db.session.execute(db.select(Property.id).filter_by(workspace_id=ws.id).limit(1)).first():
        for name, status, address, county, price, acres, lat, lon, down, rate, term in EXAMPLES:
            db.session.add(Property(
                workspace_id=ws.id, name=name, status=status, address=address, county=county,
                state="CA", price=price, acreage=acres, latitude=lat, longitude=lon,
                listing_url="https://example.com/fake-listing",
                down_payment_pct=down, loan_rate_pct=rate, loan_term_years=term,
                notes="Fake example row from flask seed. Replace with real data."))
        db.session.flush()
    if not db.session.execute(db.select(WatchArea.id).filter_by(workspace_id=ws.id).limit(1)).first():
        db.session.add(WatchArea(workspace_id=ws.id, **EXAMPLE_AREA))


def home_summary(user):
    """Card for /home. Imported lazily so package load does not pull the card module."""
    from platform_app.apps.realestate.home_card import build_home_card
    return build_home_card(user)
