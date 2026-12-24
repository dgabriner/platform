"""Side-by-side property comparison. At most 6 properties, current workspace only."""
from platform_app.apps.realestate.deals import deal_row
from platform_app.apps.realestate.geo import haversine_miles
from platform_app.apps.realestate.pipeline import DRIVE_METHOD_LABELS, status_label

MAX_COMPARE = 6
SF_LAT, SF_LON = 37.7749, -122.4194

COMPARE_ROWS = (
    ("status", "Acquisition stage"),
    ("listing_status", "Listing status"),
    ("kind", "Type"),
    ("county", "County"),
    ("price", "Price"),
    ("acreage", "Acreage"),
    ("price_per_acre", "$/acre"),
    ("straight_line_miles", "Straight-line miles from SF"),
    ("drive_minutes", "Travel time (minutes)"),
    ("drive_method", "Travel-time method"),
    ("apn", "APN"),
    ("monthly_payment", "Est. monthly payment"),
)


def parse_ids(raw_values) -> list[int]:
    """Read up to MAX_COMPARE integer ids from query values. Extra ids are dropped."""
    ids = []
    for raw in raw_values:
        text = str(raw or "").strip()
        if not text:
            continue
        parts = text.split(",") if "," in text else [text]
        for part in parts:
            part = part.strip()
            if not part:
                continue
            try:
                n = int(part)
            except ValueError:
                continue
            if n not in ids:
                ids.append(n)
            if len(ids) >= MAX_COMPARE:
                return ids
    return ids


def straight_line_from_sf(prop) -> float | None:
    if prop.latitude is None or prop.longitude is None:
        return None
    return round(haversine_miles(SF_LAT, SF_LON, prop.latitude, prop.longitude), 1)


def comparison_table(properties, desks=None) -> dict:
    """Columns are properties in the given order. desks maps property_id -> Desk."""
    desks = desks or {}
    columns = []
    for prop in properties[:MAX_COMPARE]:
        desk = desks.get(prop.id)
        deal = deal_row(prop, median_ppa=None)
        miles = None
        if desk is not None and desk.straight_line_miles is not None:
            miles = desk.straight_line_miles
        else:
            miles = straight_line_from_sf(prop)
        method = desk.drive_method if desk is not None else None
        if method is None and prop.drive_minutes is not None:
            method = "approximate"
        columns.append({
            "property": prop,
            "status": status_label(prop.status),
            "listing_status": prop.listing_status,
            "kind": prop.kind,
            "county": prop.county,
            "price": prop.price,
            "acreage": prop.acreage,
            "price_per_acre": prop.price_per_acre,
            "straight_line_miles": miles,
            "drive_minutes": prop.drive_minutes,
            "drive_method": DRIVE_METHOD_LABELS.get(method, method),
            "apn": prop.apn,
            "monthly_payment": deal["monthly_payment"],
        })
    return {"rows": COMPARE_ROWS, "columns": columns, "count": len(columns)}
