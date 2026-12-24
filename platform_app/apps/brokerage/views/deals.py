"""Browse active deals with filters, and the deal detail page.

STUB from the foundation commit: the deals slice replaces these bodies (see the spec)."""
from flask import render_template

from platform_app.apps.brokerage.access import member_required
from platform_app.apps.brokerage.views import bp


@bp.get("/deals")
@member_required
def deals():
    return render_template("brokerage/_todo.html", title="Deals")


@bp.get("/deals/<ref>")
@member_required
def deal(ref):
    return render_template("brokerage/_todo.html", title="Deal")
