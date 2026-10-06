"""Macro Portfolio Planner pages. Every page reads only the current workspace's rows."""
from flask import Blueprint, render_template

from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.models.scenario import Scenario
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db

bp = Blueprint("portfolio", __name__, url_prefix="/portfolio")


@bp.get("/")
@requires_role("viewer")
def home():
    holdings = db.session.execute(Holding.scoped().order_by(Holding.account, Holding.symbol)
                                  .limit(500)).scalars().all()
    scenarios = db.session.execute(Scenario.scoped().order_by(Scenario.id).limit(100)).scalars().all()
    total_cost = sum(h.quantity * h.cost_basis for h in holdings if h.cost_basis is not None)
    return render_template("portfolio/home.html", holdings=holdings, scenarios=scenarios,
                           total_cost=total_cost)
