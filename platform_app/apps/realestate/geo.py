"""Distances and watch-area matching without PostGIS (C7).

Works the same on SQLite and on plain Postgres: points are latitude/longitude columns,
distances are great-circle miles (haversine, mean Earth radius 3,958.7613 mi), and area
queries prefilter rows in SQL with a bounding box, then keep the ones whose haversine
distance is within the radius.

PostGIS is optional. `use_postgis()` is true only when REALESTATE_POSTGIS=1 (app config or
environment) AND the database is Postgres with the postgis extension installed. Then
`properties_in_area` asks Postgres for the ids within the radius (ST_DWithin on geography),
and the Python distance is still what the page shows. The box Postgres has no PostGIS, so
that path is not exercised by tests; nothing depends on it.
"""
import math
import os
from collections.abc import Mapping

from platform_app.core.extensions import db

EARTH_RADIUS_MILES = 3958.7613
MILES_PER_DEG_LAT = math.pi / 180.0 * EARTH_RADIUS_MILES   # about 69.09
METERS_PER_MILE = 1609.344


def haversine_miles(lat1, lon1, lat2, lon2) -> float:
    """Great-circle distance in miles between two points given in degrees."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(a)))


def bounding_box(lat, lon, radius_miles):
    """(min_lat, max_lat, min_lon, max_lon) that contains every point within `radius_miles`.

    The longitude span widens with latitude. Near a pole (or when the box would cross the
    antimeridian) the longitude range is the whole globe, so the prefilter never drops a
    point the circle contains."""
    dlat = radius_miles / MILES_PER_DEG_LAT
    min_lat, max_lat = max(-90.0, lat - dlat), min(90.0, lat + dlat)
    if min_lat <= -90.0 or max_lat >= 90.0:
        return min_lat, max_lat, -180.0, 180.0
    # Widest longitude span of the circle: asin(sin(r) / cos(lat)) on the sphere.
    r = radius_miles / EARTH_RADIUS_MILES
    ratio = math.sin(r) / math.cos(math.radians(lat))
    if ratio >= 1.0:
        return min_lat, max_lat, -180.0, 180.0
    dlon = math.degrees(math.asin(ratio))
    min_lon, max_lon = lon - dlon, lon + dlon
    if min_lon < -180.0 or max_lon > 180.0:
        return min_lat, max_lat, -180.0, 180.0
    return min_lat, max_lat, min_lon, max_lon


def _get(obj, key):
    return obj.get(key) if isinstance(obj, Mapping) else getattr(obj, key, None)


def area_matches(area, prop) -> bool:
    """True when `prop` (a Property or a dict with latitude, longitude, price, acreage) is
    inside `area`'s circle and meets every limit the area sets. No coordinates, no match."""
    lat, lon = _get(prop, "latitude"), _get(prop, "longitude")
    if lat is None or lon is None:
        return False
    if haversine_miles(_get(area, "center_lat"), _get(area, "center_lon"), lat, lon) > _get(area, "radius_miles"):
        return False
    price, acres = _get(prop, "price"), _get(prop, "acreage")
    max_price, min_acres, max_ppa = (_get(area, "max_price"), _get(area, "min_acreage"),
                                     _get(area, "max_price_per_acre"))
    if max_price is not None and (price is None or price > max_price):
        return False
    if min_acres is not None and (acres is None or acres < min_acres):
        return False
    if max_ppa is not None:
        if price is None or not acres or price / acres > max_ppa:
            return False
    return True


def postgis_available(session=None) -> bool:
    """True when the database is Postgres and the postgis extension is installed."""
    session = session or db.session
    if session.get_bind().dialect.name != "postgresql":
        return False
    return bool(session.execute(db.text(
        "SELECT 1 FROM pg_extension WHERE extname = 'postgis'")).first())


def postgis_requested() -> bool:
    from flask import current_app, has_app_context
    raw = current_app.config.get("REALESTATE_POSTGIS") if has_app_context() else None
    if raw is None:
        raw = os.environ.get("REALESTATE_POSTGIS", "")
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


def use_postgis(session=None) -> bool:
    """Opt-in PostGIS path: REALESTATE_POSTGIS=1 and the extension is present."""
    return postgis_requested() and postgis_available(session)


POSTGIS_WITHIN_SQL = (
    "SELECT id FROM re_properties WHERE workspace_id = :ws "
    "AND latitude IS NOT NULL AND longitude IS NOT NULL "
    "AND ST_DWithin(ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography, "
    "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography, :meters)"
)


def properties_in_area(area, *, limit: int = 500):
    """[(property, distance_miles)] of the area's workspace inside its circle and limits,
    nearest first. Bounding-box SQL prefilter plus haversine, or PostGIS when enabled."""
    from platform_app.apps.realestate.models.property import Property
    stmt = db.select(Property).where(Property.workspace_id == area.workspace_id,
                                     Property.latitude.is_not(None), Property.longitude.is_not(None))
    if use_postgis():
        ids = db.session.execute(db.text(POSTGIS_WITHIN_SQL), {
            "ws": area.workspace_id, "lat": area.center_lat, "lon": area.center_lon,
            "meters": area.radius_miles * METERS_PER_MILE}).scalars().all()
        stmt = stmt.where(Property.id.in_(ids))
    else:
        min_lat, max_lat, min_lon, max_lon = bounding_box(area.center_lat, area.center_lon,
                                                          area.radius_miles)
        stmt = stmt.where(Property.latitude.between(min_lat, max_lat),
                          Property.longitude.between(min_lon, max_lon))
    rows = db.session.execute(stmt.order_by(Property.id).limit(limit * 4)).scalars().all()
    out = [(p, haversine_miles(area.center_lat, area.center_lon, p.latitude, p.longitude))
           for p in rows if area_matches(area, p)]
    out.sort(key=lambda t: (t[1], t[0].id))
    return out[:limit]
