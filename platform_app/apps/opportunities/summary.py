"""Home and dashboard summary for the current workspace. No network."""
from datetime import date, timedelta

from platform_app.apps.opportunities.models.followup import FollowUp
from platform_app.apps.opportunities.models.opportunity import Opportunity
from platform_app.apps.opportunities.models.saved_search import SavedSearch
from platform_app.apps.opportunities.qualify import load_weights, score_opportunity
from platform_app.apps.opportunities.rules import (
    AWARDED,
    CLOSED,
    DECLINED,
    DISCOVERED,
    GRANT_KINDS,
    IN_PROGRESS,
    KINDS,
    LOAN_KINDS,
    SAVED_VIEWS,
    WINDOW_DAYS,
)
from platform_app.apps.opportunities.views_match import matches_saved, matches_view
from platform_app.core.extensions import db


def _rows(workspace_id):
    if workspace_id is None:
        return []
    rows = db.session.execute(
        db.select(Opportunity).where(Opportunity.workspace_id == workspace_id).limit(500)
    ).scalars().all()
    return sorted(rows, key=lambda row: (row.deadline is None, row.deadline or date.min, row.id))


def home_summary(workspace_id, today=None, view=None, saved=None):
    """Counts by type and deadlines from today through the next 30 days, inclusive.

    `today` is injectable for tests. Rows belong to `workspace_id` only.
    """
    today = today or date.today()
    end = today + timedelta(days=WINDOW_DAYS)
    rows = _rows(workspace_id)
    if view:
        rows = [row for row in rows if matches_view(row, view)]
    if saved is not None:
        rows = [row for row in rows if matches_saved(row, saved)]
    upcoming = [row for row in rows if row.deadline is not None and today <= row.deadline <= end]
    overdue = [row for row in rows if row.deadline is not None and row.deadline < today
               and row.status not in CLOSED]
    by_type = {kind: sum(1 for row in rows if row.kind == kind) for kind in KINDS}
    weights = load_weights(workspace_id)
    scored = []
    live_scores = {}
    for row in rows:
        result = score_opportunity(row, weights=weights, today=today)
        total = result["total"] if result["total"] is not None else -1
        scored.append((total, row, result))
        live_scores[row.id] = result["total"]
    scored.sort(key=lambda item: (-item[0], item[1].id))
    actionable = [
        row for _score, row, result in scored
        if row.status not in CLOSED and result["eligibility"] != "ineligible"
        and (row.deadline is None or row.deadline >= today)
    ][:8]
    discovered = [
        row for row in rows
        if row.status in DISCOVERED
    ][:8]
    grants = [row for row in rows if row.kind in GRANT_KINDS and not row.repayable]
    loans = [row for row in rows if row.repayable or row.kind in LOAN_KINDS]
    grant_funding = sum((row.amount_max or row.amount_min or 0) for row in grants)
    in_progress = [row for row in rows if row.status in IN_PROGRESS]
    missing_eligibility = [row for row in rows if (row.eligibility or "unknown") == "unknown"
                           and row.status not in CLOSED]
    follow_rows = []
    if workspace_id is not None:
        follow_rows = db.session.execute(
            db.select(FollowUp).where(
                FollowUp.workspace_id == workspace_id, FollowUp.done.is_(False),
                FollowUp.due_on <= end,
            ).order_by(FollowUp.due_on, FollowUp.id).limit(50)
        ).scalars().all()
    due_follow = [row for row in rows if row.follow_up_on is not None and row.follow_up_on <= end
                  and row.status not in CLOSED]
    decided = [row for row in rows if row.status in AWARDED or row.status in DECLINED]
    wins = [row for row in decided if row.status in AWARDED]
    success_rate = round(100.0 * len(wins) / len(decided), 1) if decided else None
    realized = sum((row.economic_benefit or row.amount_max or row.amount_min or 0) for row in wins)
    saved_searches = []
    if workspace_id is not None:
        saved_searches = db.session.execute(
            db.select(SavedSearch).where(SavedSearch.workspace_id == workspace_id)
            .order_by(SavedSearch.name).limit(50)
        ).scalars().all()
    return {
        "rows": rows,
        "upcoming": upcoming,
        "upcoming_count": len(upcoming),
        "overdue": overdue,
        "by_type": by_type,
        "total": len(rows),
        "window_days": WINDOW_DAYS,
        "today": today,
        "window_end": end,
        "actionable": actionable,
        "discovered": discovered,
        "grants": grants,
        "loans": loans,
        "grant_funding": grant_funding,
        "in_progress": in_progress,
        "missing_eligibility": missing_eligibility,
        "followups": follow_rows,
        "due_follow": due_follow,
        "success_rate": success_rate,
        "realized": realized,
        "saved_views": SAVED_VIEWS,
        "saved_searches": saved_searches,
        "view": view,
        "scored": scored[:8],
        "live_scores": live_scores,
        "weights": weights,
    }
