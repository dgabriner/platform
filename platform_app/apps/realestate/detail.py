"""Property detail (P4.4): one property of the current workspace with deal metrics vs the
shortlist median, a single map pin when lat/lon exist, status and notes.

Used by /realestate/<id> and /api/v1/properties/<id>/detail. Queries filter by the property's
workspace_id after get_scoped_or_404 in the view, so the builder works in tests without a
request context.
"""
from platform_app.apps.realestate.deals import deal_row, shortlist_deals
from platform_app.apps.realestate.models.property import Property
from platform_app.apps.realestate.pipeline import on_shortlist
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
        "on_shortlist": on_shortlist(prop.status),
        "map_point": pin,
        "provenance": field_provenance(prop),
    }


SOURCE_LABELS = {"import": "tracker sheet", "sheet": "tracker sheet", "api": "API", "page": "app page",
                 "admin": "admin", "app": "app"}


def _local_date(dt):
    from flask import current_app, has_app_context

    from platform_app.core.utils import active_display_tz, to_local
    if dt is None:
        return None
    tz = active_display_tz(current_app.config.get("DISPLAY_TZ", "America/Los_Angeles")
                           if has_app_context() else "America/Los_Angeles")
    return to_local(dt, tz).date()


def field_provenance(prop) -> list[dict]:
    """C7 dossier: every field with where it came from and the date it is as of.

    Price, shortlist status and listing status use their latest tracked change (re_changes:
    source and observed date). Other fields use the row: a tracker sheet row is as of the
    sheet's Updated date (or the last import), a row added in the app is as of its last edit.
    $/acre is derived from price and acreage, so it is as of the later of the two. A field with
    no value says so and has no source."""
    from platform_app.apps.realestate.models.change import Change
    rows = db.session.execute(db.select(Change).where(
        Change.workspace_id == prop.workspace_id, Change.property_id == prop.id)
        .order_by(Change.id.desc()).limit(500)).scalars().all()

    def latest(*kinds):
        return next((c for c in rows if c.kind in kinds), None)

    created = latest("created")
    if prop.source == "sheet":
        last_import = next((c for c in rows if c.source == "import"), None)
        row_src = ("tracker sheet", prop.source_updated_on or (last_import.observed_on if last_import else None))
    else:
        row_src = (SOURCE_LABELS.get(created.source, created.source) if created else "app",
                   _local_date(prop.updated_at or prop.created_at))

    def from_change(c):
        return (SOURCE_LABELS.get(c.source, c.source), c.observed_on) if c else row_src

    price_src = from_change(latest("created", "price_drop", "price_rise"))
    coords = (f"{prop.latitude:.4f}, {prop.longitude:.4f}"
              if prop.latitude is not None and prop.longitude is not None else None)
    ppa = prop.price_per_acre
    ppa_asof = max(d for d in (price_src[1], row_src[1]) if d) if (price_src[1] or row_src[1]) else None
    fields = [
        ("kind", "Type", prop.kind, row_src),
        ("apn", "APN", prop.apn, row_src),
        ("address", "Address (situs)", prop.address, row_src),
        ("county", "County", prop.county, row_src),
        ("state", "State", prop.state, row_src),
        ("acreage", "Acreage (listed, not parcel geometry)", prop.acreage, row_src),
        ("drive_minutes", "Drive time (minutes from San Francisco)", prop.drive_minutes, row_src),
        ("coordinates", "Coordinates", coords, row_src),
        ("price", "Price", prop.price, price_src),
        ("price_per_acre", "$/acre (derived)", None if ppa is None else round(ppa, 2), ("derived", ppa_asof)),
        ("status", "Shortlist status", prop.status, from_change(latest("status", "created"))),
        ("listing_status", "Listing status", prop.listing_status,
         from_change(latest("listing_status")) if latest("listing_status") else row_src),
        ("listing_url", "Listing link (never fetched)",
         prop.listing_url if (prop.listing_url or "").startswith(("https://", "http://")) else None, row_src),
    ]
    out = []
    for key, label, value, (src, as_of) in fields:
        has = value not in (None, "")
        out.append({"field": key, "label": label, "value": value if has else None,
                    "source": src if has else None, "as_of": as_of if has else None})
    return out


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
