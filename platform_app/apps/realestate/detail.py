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


def property_history(prop) -> dict:
    """C7: price history (created and price change rows, oldest first), the latest 50 changes
    (newest first) and the enabled watch areas this property matches, with distance."""
    from platform_app.apps.realestate.geo import area_matches, haversine_miles
    from platform_app.apps.realestate.models.change import Change
    from platform_app.apps.realestate.models.watch_area import WatchArea
    base = db.select(Change).where(Change.workspace_id == prop.workspace_id, Change.property_id == prop.id)
    prices = db.session.execute(base.where(
        Change.kind.in_(("created", "price_drop", "price_rise")), Change.price.is_not(None))
        .order_by(Change.observed_on, Change.id).limit(200)).scalars().all()
    changes = db.session.execute(base.where(Change.kind != "created")
                                 .order_by(Change.id.desc()).limit(50)).scalars().all()
    areas = db.session.execute(db.select(WatchArea).where(
        WatchArea.workspace_id == prop.workspace_id, WatchArea.enabled.is_(True))
        .order_by(WatchArea.name, WatchArea.id).limit(50)).scalars().all()
    matches = [{"area": a, "distance_miles": round(haversine_miles(a.center_lat, a.center_lon,
                                                                   prop.latitude, prop.longitude), 1)}
               for a in areas if area_matches(a, prop)]
    return {
        "price_history": [{"date": c.observed_on, "price": c.price, "kind": c.kind, "source": c.source}
                          for c in prices],
        "changes": changes,
        "area_matches": matches,
    }
