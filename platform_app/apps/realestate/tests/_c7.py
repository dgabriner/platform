"""Shared helpers for the C7 tests (fixture paths, the test watch area)."""
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "c7_sheet"
SF = (37.7749, -122.4194)


def sheet(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def ring_area(db, workspace_id=None, **over):
    """The fixture README's area: 150 miles around SF, max $500,000, min 5 acres."""
    from platform_app.apps.realestate.models.watch_area import WatchArea
    from platform_app.core.workspaces import ensure_default_workspace
    vals = dict(name="Example 3 hour ring from SF (fake)", center_lat=SF[0], center_lon=SF[1],
                radius_miles=150.0, max_price=500000.0, min_acreage=5.0, enabled=True,
                workspace_id=workspace_id or ensure_default_workspace().id)
    vals.update(over)
    area = WatchArea(**vals)
    db.session.add(area)
    db.session.commit()
    return area
