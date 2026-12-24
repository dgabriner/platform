"""Market at a glance: KPIs, the deal board, price bands, pipeline and sourced reference prices.

STUB from the foundation commit: the market slice replaces this body."""
from flask import render_template

from platform_app.apps.brokerage.access import member_required
from platform_app.apps.brokerage.views import bp


@bp.get("/market")
@member_required
def market():
    return render_template("brokerage/_todo.html", title="Market")
