"""Post, edit and change the status of listings (sellers, brokers, managers).

STUB from the foundation commit: the sell slice replaces these bodies (see the spec)."""
from flask import render_template

from platform_app.apps.brokerage.access import role_required
from platform_app.apps.brokerage.views import bp


@bp.get("/sell")
@role_required("seller", "broker")
def my_listings():
    return render_template("brokerage/_todo.html", title="My listings")


@bp.route("/sell/new", methods=["GET", "POST"])
@role_required("seller", "broker")
def listing_new():
    return render_template("brokerage/_todo.html", title="Post a deal")


@bp.route("/sell/<ref>/edit", methods=["GET", "POST"])
@role_required("seller", "broker")
def listing_edit(ref):
    return render_template("brokerage/_todo.html", title="Edit deal")


@bp.post("/sell/<ref>/status")
@role_required("seller", "broker")
def listing_status(ref):
    return render_template("brokerage/_todo.html", title="Deal status")
