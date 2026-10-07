"""Watch area (C7): a circle (center + radius in miles) with optional price and acreage limits.

A property "matches" an area when it has coordinates inside the circle and meets every limit
that is set (geo.area_matches). A property that starts to match an enabled area (a new listing
inside it, or a price cut that brings it under the limit) records an `area_match` change, which
becomes an inbox alert (changes.py)."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow

MAX_RADIUS_MILES = 500.0


class WatchArea(WorkspaceScoped, db.Model):
    __tablename__ = "re_watch_areas"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    center_lat = db.Column(db.Float, nullable=False)
    center_lon = db.Column(db.Float, nullable=False)
    radius_miles = db.Column(db.Float, nullable=False)
    max_price = db.Column(db.Float, nullable=True)
    min_acreage = db.Column(db.Float, nullable=True)
    max_price_per_acre = db.Column(db.Float, nullable=True)
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __str__(self):
        return self.name

    def __repr__(self):
        return f"<WatchArea {self.id}>"


def check_area(center_lat, center_lon, radius_miles, max_price=None, min_acreage=None,
               max_price_per_acre=None):
    """Validate area numbers; returns them as floats or raises ValueError."""
    import math
    vals = {"center_lat": center_lat, "center_lon": center_lon, "radius_miles": radius_miles}
    for k, v in vals.items():
        if v is None:
            raise ValueError(f"{k} is required")
    out = {}
    for k, v in {**vals, "max_price": max_price, "min_acreage": min_acreage,
                 "max_price_per_acre": max_price_per_acre}.items():
        if v is None:
            out[k] = None
            continue
        v = float(v)
        if not math.isfinite(v):
            raise ValueError(f"{k} must be a finite number")
        out[k] = v
    if not -90 <= out["center_lat"] <= 90:
        raise ValueError("center_lat must be between -90 and 90")
    if not -180 <= out["center_lon"] <= 180:
        raise ValueError("center_lon must be between -180 and 180")
    if not 0 < out["radius_miles"] <= MAX_RADIUS_MILES:
        raise ValueError(f"radius_miles must be above 0 and at most {MAX_RADIUS_MILES:g}")
    for k in ("max_price", "min_acreage", "max_price_per_acre"):
        if out[k] is not None and out[k] < 0:
            raise ValueError(f"{k} must be 0 or more")
    return out
