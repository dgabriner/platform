"""Holding detail (P4.3): one holding of the current workspace, with its allocation share,
linked series chart data, cost-basis badge when priced from cost, and workspace scenarios.

Scenarios are portfolio-wide (pf_scenarios has no holding foreign key). The detail page lists
this workspace's scenarios so the holding is read next to the macro what-ifs that apply to the
book. Used by /portfolio/holdings/<id> and /api/v1/portfolio/holdings/<id>/detail.

Queries filter by the holding's workspace_id (the view already used get_scoped_or_404), so the
builder works in tests without a request context and never pulls another workspace's rows.
"""
from platform_app.apps.portfolio.allocation import holding_allocation
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.models.scenario import Scenario
from platform_app.core.extensions import db


def holding_detail(holding) -> dict:
    """Build the detail payload for one holding already resolved in its workspace."""
    from platform_app.core.models import Series

    ws_id = holding.workspace_id
    holdings = db.session.execute(
        db.select(Holding).where(Holding.workspace_id == ws_id)
        .order_by(Holding.account, Holding.symbol).limit(500)).scalars().all()
    allocation = holding_allocation(holdings)
    row = next((r for r in allocation["rows"] if r["holding"].id == holding.id), None)
    scenarios = db.session.execute(
        db.select(Scenario).where(Scenario.workspace_id == ws_id)
        .order_by(Scenario.id).limit(100)).scalars().all()
    sid = holding.series_id
    return {
        "holding": holding,
        "series": db.session.get(Series, sid) if sid else None,
        "row": row,
        "allocation_total": allocation["total"],
        "scenarios": scenarios,
    }
