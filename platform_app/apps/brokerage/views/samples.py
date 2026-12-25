"""POST /brokerage/samples: hide or show Counterparty sample rows for this browser."""
from flask import current_app, redirect, request

from platform_app.apps.brokerage import samples
from platform_app.apps.brokerage.access import member_required
from platform_app.apps.brokerage.views import bp


@bp.post("/samples")
@member_required
def samples_toggle():
    hide = request.form.get("hide") == "1"
    resp = redirect(samples.safe_next(request.form.get("next")))
    secure = bool(current_app.config.get("SESSION_COOKIE_SECURE"))
    if hide:
        resp.set_cookie(samples.COOKIE, "1", max_age=samples.COOKIE_MAX_AGE, httponly=True,
                        samesite="Lax", secure=secure, path="/")
    else:
        resp.delete_cookie(samples.COOKIE, path="/", samesite="Lax", secure=secure)
    return resp
