"""Manager Mode setup from the browser for the platform owner.

The live server has no shell for `flask brokerage make-manager`, so the owner of the default
workspace (signed in with the core email login) can create a brokerage manager here: a NEW,
separate phone-only account. It is never the owner's own account: a phone and a 4 to 6 digit PIN
must not open /admin or any other workspace (access.has_core_rights). After it is created the
browser switches to that manager account. Nobody else can use this page; invites never grant
manager. GET only shows the form.
"""
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from platform_app.apps.brokerage import access, services
from platform_app.apps.brokerage.constants import ROLE_VALUES
from platform_app.apps.brokerage.views import bp
from platform_app.core.extensions import db


@bp.route("/setup", methods=["GET", "POST"])
def setup():
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login", next=request.path))
    if getattr(current_user, "is_service_account", False) or not current_user.is_platform_owner:
        abort(403)
    error, values = None, {"name": current_user.name or "", "role": "broker", "phone": "", "company": ""}
    if request.method == "POST":
        values = {k: (request.form.get(k) or "").strip() for k in ("name", "role", "phone", "company")}
        pin, confirm = request.form.get("pin", ""), request.form.get("confirm", "")
        problem = access.pin_problem(pin, confirm)
        if problem:
            error = problem
        elif values["role"] not in ROLE_VALUES:
            error = "Pick seller, buyer or broker."
        else:
            try:
                member = services.create_member(phone=values["phone"], pin=pin, name=values["name"],
                                                role=values["role"], company=values["company"] or None,
                                                is_manager=True)
                services.sign_in(member)
                db.session.commit()
            except ValueError as exc:
                db.session.rollback()
                error = str(exc)
            else:
                flash("Your manager account is ready. Make a QR invite to bring people in.", "success")
                return redirect(url_for("brokerage.manager"))
    return render_template("brokerage/setup.html", error=error, values=values), (400 if error else 200)
