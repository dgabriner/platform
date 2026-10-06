"""Property detail (P4.4): one property of the current workspace with deal metrics vs the
shortlist median, a single map pin when lat/lon exist, status and notes.

Used by /realestate/<id> and /api/v1/properties/<id>/detail. Queries filter by the property's
workspace_id after get_scoped_or_404 in the view, so the builder works in tests without a
request context.
"""
from platform_app.apps.realestate.deals import deal_row, shortlist_deals
from platform_app.apps.realestate.models.property import Property
from platform_app.core.extensions import db


def property_detail(prop) -> dict:
    """Build the detail payload for one property already resolved in its workspace."""
    siblings = db.session.execute(
        db.select(Property).where(Property.workspace_id == prop.workspace_id)
        .order_by(Property.id.desc()).limit(500)).scalars().all()
    deals = shortlist_deals(siblings)
    row = deal_row(prop, median_ppa=deals["median_ppa"])
    pin = None
    if prop.latitude is not None and prop.longitude is not None:
        pin = {"name": prop.name, "lat": prop.latitude, "lon": prop.longitude}
    return {
        "property": prop,
        "deal": row,
        "median_ppa": deals["median_ppa"],
        "shortlist_count": deals["count"],
        "on_shortlist": prop.status != "passed",
        "map_point": pin,
    }
