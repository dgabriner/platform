"""Sign in with phone and PIN, sign out, join from an invite link (QR), PIN reset link, Me.

STUB from the foundation commit: the auth slice replaces these bodies (see the spec)."""
from flask import render_template

from platform_app.apps.brokerage.access import member_required
from platform_app.apps.brokerage.views import bp


@bp.route("/login", methods=["GET", "POST"])
def login():
    return render_template("brokerage/_todo.html", title="Sign in")


@bp.post("/logout")
def logout():
    return render_template("brokerage/_todo.html", title="Sign out")


@bp.route("/join/<token>", methods=["GET", "POST"])
def join(token):
    return render_template("brokerage/_todo.html", title="Join")


@bp.route("/pin/<token>", methods=["GET", "POST"])
def pin_reset(token):
    return render_template("brokerage/_todo.html", title="New PIN")


@bp.route("/me", methods=["GET", "POST"])
@member_required
def me():
    return render_template("brokerage/_todo.html", title="Me")
