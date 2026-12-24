"""Synthetic workbench examples. Fake rows only; never live listings.

Four property types for the California acquisition workbench: an inexpensive rural home,
vacant acreage, an agricultural parcel, and an urban commercial space. Notes use the
registered seed text so the example badge shows. Links use example.com and are never fetched.
"""
from platform_app.core.example import SEED_NOTE

WORKBENCH_NOTE = SEED_NOTE

# name, status, kind, address, county, price, acres, lat, lon, drive_minutes, listing_status, apn
WORKBENCH_EXAMPLES = (
    ("Example Lake County rural home (fake)", "discovered", "listing",
     "10 Example Cabin Road (fake)", "Lake", 189000.0, 1.2, 39.043, -122.915, 180, "active",
     "EX-LAKE-001"),
    ("Example Mendocino vacant acreage (fake)", "researching", "parcel",
     "20 Example Ridge Road (fake)", "Mendocino", 240000.0, 18.0, 39.150, -123.200, 210, "active",
     "EX-MENDO-018"),
    ("Example Yolo agricultural parcel (fake)", "shortlisted", "parcel",
     "30 Example Farm Road (fake)", "Yolo", 680000.0, 40.0, 38.680, -121.900, 120, "active",
     "EX-YOLO-040"),
    ("Example Oakland commercial space (fake)", "contacted", "listing",
     "40 Example Avenue (fake)", "Alameda", 525000.0, 0.08, 37.804, -122.271, 25, "active",
     "EX-ALA-008"),
)


def load_workbench_examples(workspace_id: int) -> dict:
    """Insert any missing example rows. Idempotent by name. Returns added count."""
    from platform_app.apps.realestate.models.property import Property
    from platform_app.core.extensions import db

    existing = {
        p.name for p in db.session.execute(
            db.select(Property).where(Property.workspace_id == workspace_id)
        ).scalars()
    }
    added = 0
    for (name, status, kind, address, county, price, acres, lat, lon, drive, listing_status,
         apn) in WORKBENCH_EXAMPLES:
        if name in existing:
            continue
        db.session.add(Property(
            workspace_id=workspace_id, name=name, status=status, kind=kind, address=address,
            county=county, state="CA", price=price, acreage=acres, latitude=lat, longitude=lon,
            drive_minutes=drive, listing_status=listing_status, apn=apn,
            listing_url="https://example.com/fake-workbench",
            notes=WORKBENCH_NOTE,
        ))
        added += 1
    if added:
        db.session.commit()
    return {"added": added, "total": len(WORKBENCH_EXAMPLES)}
