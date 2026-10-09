"""Portfolio value card for the home dashboard."""
from flask import url_for

from platform_app.apps.portfolio.allocation import holding_allocation
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.core.example import looks_like_example
from platform_app.core.extensions import db
from platform_app.core.home_cards import card


def build_home_card(user):
    href = url_for("portfolio.home")
    rows = db.session.execute(Holding.scoped().order_by(Holding.symbol).limit(500)).scalars().all()
    if not rows:
        return card("portfolio", "Portfolio", href, "No holdings yet",
                    "Add a holding to see a value.", empty=True)
    total = holding_allocation(rows)["total"]
    example = any(looks_like_example(h.name, h.notes, h.symbol) for h in rows)
    noun = "holding" if len(rows) == 1 else "holdings"
    detail = f"{len(rows)} {noun}"
    if example:
        detail += ". Example figures from the demo seed, not live prices."
    return card("portfolio", "Portfolio", href, f"${total:,.2f}", detail, example=example)
