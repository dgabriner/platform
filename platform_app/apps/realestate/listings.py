"""Filter and sort the property shortlist.

The acreage-hunt preset is the California search Danny uses day to day: 5 to 20 acres,
$200k to $350k, and about 4 hours (240 minutes) from San Francisco. It is a link on the
home page, not a hidden default. With no query args the shortlist is unchanged.
"""
from platform_app.apps.realestate import STATUSES

SORTS = ("name", "price", "acres", "drive")
ORDERS = ("asc", "desc")

# Visible preset. max_drive is minutes.
HUNT_QUERY = {
    "min_acres": 5,
    "max_acres": 20,
    "min_price": 200000,
    "max_price": 350000,
    "max_drive": 240,
    "sort": "price",
    "order": "asc",
}


def _number(args, key, cast):
    raw = args.get(key)
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return cast(text)
    except (TypeError, ValueError):
        return None


def listing_filters(args) -> dict:
    """Read filter query args. Unknown status, sort, or order values are ignored."""
    status = str(args.get("status") or "").strip()
    if status not in STATUSES:
        status = ""
    sort = str(args.get("sort") or "").strip()
    if sort not in SORTS:
        sort = ""
    order = str(args.get("order") or "asc").strip()
    if order not in ORDERS:
        order = "asc"
    return {
        "status": status,
        "sort": sort,
        "order": order,
        "min_price": _number(args, "min_price", float),
        "max_price": _number(args, "max_price", float),
        "min_acres": _number(args, "min_acres", float),
        "max_acres": _number(args, "max_acres", float),
        "max_drive": _number(args, "max_drive", int),
    }


def _sort_value(prop, sort: str):
    if sort == "name":
        return (prop.name or "").lower()
    if sort == "price":
        return prop.price
    if sort == "acres":
        return prop.acreage
    if sort == "drive":
        return prop.drive_minutes
    return None


def apply_listing_query(rows, filters: dict) -> list:
    """Filter then sort. Rows missing the sort field stay at the end, in their prior order."""
    out = []
    for prop in rows:
        if filters["status"] and prop.status != filters["status"]:
            continue
        if filters["min_price"] is not None and (prop.price is None or prop.price < filters["min_price"]):
            continue
        if filters["max_price"] is not None and (prop.price is None or prop.price > filters["max_price"]):
            continue
        if filters["min_acres"] is not None and (prop.acreage is None or prop.acreage < filters["min_acres"]):
            continue
        if filters["max_acres"] is not None and (prop.acreage is None or prop.acreage > filters["max_acres"]):
            continue
        if filters["max_drive"] is not None and (
            prop.drive_minutes is None or prop.drive_minutes > filters["max_drive"]
        ):
            continue
        out.append(prop)
    sort = filters["sort"]
    if not sort:
        return out
    present = [p for p in out if _sort_value(p, sort) is not None]
    missing = [p for p in out if _sort_value(p, sort) is None]
    present.sort(key=lambda p: _sort_value(p, sort), reverse=filters["order"] == "desc")
    return present + missing
