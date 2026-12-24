"""Manager Mode: invites (QR codes) and members.

STUB from the foundation commit: the manager slice replaces these bodies (see the spec)."""
from flask import render_template

from platform_app.apps.brokerage.access import manager_required
from platform_app.apps.brokerage.views import bp


@bp.get("/manager")
@manager_required
def manager():
    return render_template("brokerage/_todo.html", title="Manager")


@bp.route("/manager/invites", methods=["GET", "POST"])
@manager_required
def invites():
    return render_template("brokerage/_todo.html", title="Invites")


@bp.get("/manager/invites/<int:invite_id>")
@manager_required
def invite_show(invite_id):
    return render_template("brokerage/_todo.html", title="Invite")


@bp.post("/manager/invites/<int:invite_id>/revoke")
@manager_required
def invite_revoke(invite_id):
    return render_template("brokerage/_todo.html", title="Revoke")


@bp.get("/manager/members")
@manager_required
def members():
    return render_template("brokerage/_todo.html", title="Members")


@bp.get("/manager/members/<int:member_id>")
@manager_required
def member_show(member_id):
    return render_template("brokerage/_todo.html", title="Member")


@bp.post("/manager/members/<int:member_id>/<action>")
@manager_required
def member_action(member_id, action):
    return render_template("brokerage/_todo.html", title="Member action")
