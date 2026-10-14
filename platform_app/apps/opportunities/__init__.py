"""Opportunities (opportunities app).

Track grants, loans and business leads alongside Real Estate Watch.
Rows are workspace scoped. Seed rows carry SEED_NOTE, registered with core.example so
row_badge shows them as example data (this table has no meta column).
"""
from datetime import date, timedelta

from platform_app.core.example import register_seed_texts
from platform_app.core.manifest import AppManifest, NavItem

APP = AppManifest(
    name="opportunities",
    title="Opportunities",
    description="Track grants, loans and business leads alongside Real Estate Watch.",
    nav=[NavItem("Opportunities", "opportunities.home", login_required=True)],
    home_endpoint="opportunities.home",
    order=135,
    table_prefix="opp_",
)

SEED_NOTE = "Fake example opportunity from flask seed. Replace with real data."
register_seed_texts(SEED_NOTE)

# Fixture rows only. Every source URL is on meta.example and is never fetched.
EXAMPLES = (
    ("Example rural energy grant (fake)", "grant", "https://meta.example/grants/rural-energy",
     5000.0, 25000.0, 10, "researching", "farm", SEED_NOTE),
    ("Example operating loan (fake)", "loan", "https://meta.example/loans/operating",
     10000.0, 80000.0, 30, "applying", "sf_lv", SEED_NOTE),
    ("Example equipment lead (fake)", "business", "https://meta.example/leads/equipment",
     2000.0, 15000.0, 45, "new", "personal", SEED_NOTE),
    ("Example creek parcel lead (fake)", "land", "https://meta.example/land/creek",
     150000.0, 220000.0, 5, "won", "sf_state", SEED_NOTE),
)


def seed():
    """Called by `flask seed` when the app is enabled: fake example rows in the default
    workspace, only if it has none yet (idempotent). Deadlines are offsets from the seed day
    so the 30-day window stays meaningful. Nothing is fetched."""
    from platform_app.apps.opportunities.models.opportunity import Opportunity
    from platform_app.core.extensions import db
    from platform_app.core.workspaces import ensure_default_workspace

    ws = ensure_default_workspace()
    if db.session.execute(db.select(Opportunity.id).filter_by(workspace_id=ws.id).limit(1)).first():
        return
    today = date.today()
    for name, kind, url, amount_min, amount_max, days, status, area, notes in EXAMPLES:
        db.session.add(Opportunity(
            workspace_id=ws.id, name=name, kind=kind, source_url=url,
            amount_min=amount_min, amount_max=amount_max,
            deadline=today + timedelta(days=days), status=status, owner_area=area, notes=notes,
        ))


def dashboard_panel(user):
    """HTML card on /dashboard: upcoming deadlines and counts by type. `user` is unused;
    the card is the current workspace, same as the home page."""
    from flask import render_template

    from platform_app.apps.opportunities.rules import KIND_LABELS, OWNER_AREA_LABELS
    from platform_app.apps.opportunities.summary import home_summary
    from platform_app.core.workspaces import current_workspace_id

    del user
    summary = home_summary(current_workspace_id())
    return render_template(
        "opportunities/_dashboard_panel.html", summary=summary, kind_labels=KIND_LABELS,
        owner_labels=OWNER_AREA_LABELS,
    )
