"""A broker's contacts, sharing a deal with contacts, and "Shared with me" for everyone.

STUB from the foundation commit: the contacts slice replaces these bodies (see the spec)."""
from flask import render_template

from platform_app.apps.brokerage.access import member_required, role_required
from platform_app.apps.brokerage.views import bp


@bp.get("/contacts")
@role_required("broker")
def contacts():
    return render_template("brokerage/_todo.html", title="Contacts")


@bp.route("/contacts/new", methods=["GET", "POST"])
@role_required("broker")
def contact_new():
    return render_template("brokerage/_todo.html", title="New contact")


@bp.route("/contacts/<int:contact_id>/edit", methods=["GET", "POST"])
@role_required("broker")
def contact_edit(contact_id):
    return render_template("brokerage/_todo.html", title="Edit contact")


@bp.post("/contacts/<int:contact_id>/delete")
@role_required("broker")
def contact_delete(contact_id):
    return render_template("brokerage/_todo.html", title="Delete contact")


@bp.route("/deals/<ref>/share", methods=["GET", "POST"])
@role_required("broker")
def share(ref):
    return render_template("brokerage/_todo.html", title="Share deal")


@bp.get("/shared")
@member_required
def shared():
    return render_template("brokerage/_todo.html", title="Shared with me")
