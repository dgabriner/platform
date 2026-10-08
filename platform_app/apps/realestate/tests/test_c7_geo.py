"""C7 geometry without PostGIS: haversine, bounding-box prefilter, area matching."""
import math

import pytest

from platform_app.apps.realestate.geo import (
    MILES_PER_DEG_LAT, area_matches, bounding_box, haversine_miles, postgis_requested,
    properties_in_area, use_postgis,
)

from ._c7 import SF, ring_area


def _destination(lat, lon, bearing_deg, miles):
    """Point `miles` from (lat, lon) on `bearing_deg` (spherical, same radius as geo.py)."""
    r = miles / 3958.7613
    p1, l1, b = math.radians(lat), math.radians(lon), math.radians(bearing_deg)
    p2 = math.asin(math.sin(p1) * math.cos(r) + math.cos(p1) * math.sin(r) * math.cos(b))
    l2 = l1 + math.atan2(math.sin(b) * math.sin(r) * math.cos(p1), math.cos(r) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), math.degrees(l2)


def test_haversine_hand_checked_values():
    assert haversine_miles(0, 0, 1, 0) == pytest.approx(69.0934, abs=1e-3)   # 2*pi*R/360
    assert MILES_PER_DEG_LAT == pytest.approx(69.0934, abs=1e-3)
    assert haversine_miles(*SF, 38.5816, -121.4944) == pytest.approx(75.0, abs=0.1)  # SF to Sacramento
    assert haversine_miles(*SF, *SF) == 0.0
    assert haversine_miles(*SF, 38.40, -122.70) == pytest.approx(45.8, abs=0.05)     # fixture R-001
    assert haversine_miles(*SF, 41.50, -122.30) == pytest.approx(257.5, abs=0.05)    # fixture R-003


@pytest.mark.parametrize("lat,lon,radius", [(37.7749, -122.4194, 150), (60.0, 10.0, 300), (-33.9, 18.4, 25)])
def test_bounding_box_contains_the_whole_circle(lat, lon, radius):
    min_lat, max_lat, min_lon, max_lon = bounding_box(lat, lon, radius)
    for bearing in range(0, 360, 5):
        plat, plon = _destination(lat, lon, bearing, radius * 0.999)
        assert min_lat <= plat <= max_lat and min_lon <= plon <= max_lon, bearing
    assert max_lat - min_lat == pytest.approx(2 * radius / MILES_PER_DEG_LAT)


def test_bounding_box_near_pole_or_antimeridian_is_full_longitude():
    assert bounding_box(89.5, 0, 100)[2:] == (-180.0, 180.0)
    assert bounding_box(10.0, 179.9, 50)[2:] == (-180.0, 180.0)


def test_area_matches_radius_and_limits():
    area = {"center_lat": SF[0], "center_lon": SF[1], "radius_miles": 150.0, "max_price": 500000.0,
            "min_acreage": 5.0, "max_price_per_acre": None}
    near = {"latitude": 38.40, "longitude": -122.70, "price": 480000.0, "acreage": 20.0}
    assert area_matches(area, near)
    assert not area_matches(area, {**near, "latitude": 41.50, "longitude": -122.30})  # 257 mi
    assert not area_matches(area, {**near, "price": 520000.0})
    assert not area_matches(area, {**near, "price": None})       # a limit needs the value
    assert not area_matches(area, {**near, "acreage": 2.0})
    assert not area_matches(area, {**near, "latitude": None})    # no coordinates, no match
    ppa = {**area, "max_price": None, "min_acreage": None, "max_price_per_acre": 20000.0}
    assert not area_matches(ppa, near)                           # 24,000 per acre
    assert area_matches(ppa, {**near, "price": 400000.0})        # 20,000 per acre (inclusive)
    assert not area_matches(ppa, {**near, "acreage": 0.0})


def test_properties_in_area_prefilter_and_order(app, db, make_workspace):
    from platform_app.apps.realestate.models.property import Property
    area = ring_area(db, max_price=None, min_acreage=None, radius_miles=60.0)
    corner = _destination(*SF, 45, 75)       # inside the bounding box corner, outside the circle
    rows = {"far": (38.95, -121.10), "near": (38.40, -122.70), "nearer": (37.90, -122.30),
            "corner": corner, "edge": _destination(*SF, 200, 59.5)}
    for name, (lat, lon) in rows.items():
        db.session.add(Property(name=name, latitude=lat, longitude=lon, workspace_id=area.workspace_id))
    db.session.add(Property(name="no coords", workspace_id=area.workspace_id))
    other = make_workspace("other-geo")
    db.session.add(Property(name="other ws", latitude=37.78, longitude=-122.42, workspace_id=other.id))
    db.session.commit()
    min_lat, max_lat, min_lon, max_lon = bounding_box(area.center_lat, area.center_lon, 60.0)
    assert min_lat <= corner[0] <= max_lat and min_lon <= corner[1] <= max_lon
    hits = properties_in_area(area)
    assert [p.name for p, _ in hits] == ["nearer", "near", "edge"]
    assert [round(d, 1) for _, d in hits] == sorted(round(d, 1) for _, d in hits)
    assert hits[-1][1] == pytest.approx(59.5, abs=0.01)


def test_postgis_is_opt_in_and_never_required(app, monkeypatch):
    monkeypatch.delenv("REALESTATE_POSTGIS", raising=False)
    assert postgis_requested() is False and use_postgis() is False   # default: Python path
    app.config["REALESTATE_POSTGIS"] = "1"
    assert postgis_requested() is True
    from platform_app.core.extensions import db
    if db.engine.dialect.name == "sqlite":
        assert use_postgis() is False                                # capability check says no
    app.config["REALESTATE_POSTGIS"] = "0"
    assert use_postgis() is False
