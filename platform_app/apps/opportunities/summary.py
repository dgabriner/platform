"""Home and dashboard summary for the current workspace. No network."""
from datetime import date, timedelta

from platform_app.apps.opportunities.models.opportunity import Opportunity
from platform_app.apps.opportunities.rules import KINDS, WINDOW_DAYS
from platform_app.core.extensions import db


def home_summary(workspace_id, today=None):
    """Counts by type and deadlines from today through the next 30 days, inclusive.

    `today` is injectable for tests. Rows belong to `workspace_id` only.
    """
    today = today or date.today()
    end = today + timedelta(days=WINDOW_DAYS)
    if workspace_id is None:
        rows = []
    else:
        rows = db.session.execute(
            db.select(Opportunity).where(Opportunity.workspace_id == workspace_id).limit(500)
        ).scalars().all()
        rows = sorted(rows, key=lambda row: (row.deadline is None, row.deadline or date.min, row.id))
    upcoming = [row for row in rows if row.deadline is not None and today <= row.deadline <= end]
    by_type = {kind: sum(1 for row in rows if row.kind == kind) for kind in KINDS}
    return {
        "rows": rows,
        "upcoming": upcoming,
        "upcoming_count": len(upcoming),
        "by_type": by_type,
        "total": len(rows),
        "window_days": WINDOW_DAYS,
        "today": today,
        "window_end": end,
    }
