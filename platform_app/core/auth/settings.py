"""Signed-in account settings: profile, password, timezone, and which apps show in the nav."""
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user

from platform_app.core import registry
from platform_app.core.auth import rate_limit as pw_limit
from platform_app.core.auth.security import stamp_auth_rev
from platform_app.core.extensions import db
from platform_app.core.models import User

bp = Blueprint("settings", __name__)


def hidden_apps_for(user) -> set[str]:
    """App names this user has hidden. Anonymous users and service accounts hide nothing."""
    if not getattr(user, "is_authenticated", False):
        return set()
    reader = getattr(user, "hidden_app_set", None)
    return reader() if callable(reader) else set()


def _valid_timezone(name: str) -> bool:
    if not name:
        return True
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def _save_profile(user):
    name = request.form.get("name", "").strip()[:120]
    email = request.form.get("email", "").strip().lower()
    timezone = request.form.get("timezone", "").strip()
    if "@" not in email or len(email) > 255 or " " in email:
        return "Please enter a valid email."
    if not _valid_timezone(timezone):
        return "Timezone must be an IANA name, for example America/Los_Angeles."
    if email != user.email:
        ip = request.remote_addr
        if pw_limit.is_password_rate_limited(email, ip):
            return "too-many"
        current = request.form.get("current_password", "")
        if not user.check_password(current):
            pw_limit.record_password_failure(email, ip)
            return "Current password is required to change the email, and it did not match."
        taken = db.session.execute(db.select(User).filter_by(email=email)).scalar()
        if taken is not None and taken.id != user.id:
            return "An account with that email already exists."
        pw_limit.clear_password_failures(email, ip)
        user.email = email
    user.name = name
    user.timezone = timezone or None
    return None


def _save_password(user):
    ip = request.remote_addr
    if pw_limit.is_password_rate_limited(user.email, ip):
        return "too-many"
    current = request.form.get("current_password", "")
    new = request.form.get("new_password", "")
    confirm = request.form.get("confirm", "")
    if not user.check_password(current):
        pw_limit.record_password_failure(user.email, ip)
        return "Current password did not match."
    if len(new) < 8:
        return "Password must be at least 8 characters."
    if new != confirm:
        return "Passwords do not match."
    pw_limit.clear_password_failures(user.email, ip)
    user.change_password(new)
    # get_id() now carries the new auth_rev: re-issue this browser's session (and its
    # remember-me cookie, if it had one) so only the other sessions are signed out.
    remember = current_app.config.get("REMEMBER_COOKIE_NAME", "remember_token") in request.cookies
    login_user(user, remember=remember)
    stamp_auth_rev(user)
    return None


def _save_apps(user):
    enabled = registry.enabled_names()
    shown = set(request.form.getlist("show_app"))
    hidden = [name for name in enabled if name not in shown]
    user.set_hidden_apps(hidden)
    return None


@bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    user = current_user._get_current_object()
    error = None
    status = 200
    if request.method == "POST":
        kind = request.form.get("form")
        if kind == "profile":
            error = _save_profile(user)
        elif kind == "password":
            error = _save_password(user)
        elif kind == "apps":
            error = _save_apps(user)
        else:
            error = "That settings form is not recognized."
        if error == "too-many":
            db.session.rollback()
            error = "Too many attempts. Try again later."
            status = 429
        elif error:
            db.session.rollback()
            status = 400
        else:
            db.session.commit()
            flash("Settings saved.", "success")
            return redirect(url_for("settings.settings"))
    apps = registry.manifests(registry.enabled_names())
    hidden = user.hidden_app_set()
    return render_template(
        "auth/settings.html", error=error, apps=apps, hidden=hidden,
        server_tz=_server_tz()), status


def _server_tz() -> str:
    return current_app.config.get("DISPLAY_TZ", "America/Los_Angeles")
