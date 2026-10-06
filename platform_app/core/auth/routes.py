import logging
from urllib.parse import urlparse

from markupsafe import Markup
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_user, logout_user

from platform_app.core.auth.decorators import login_required, requires_role
from platform_app.core.extensions import db
from platform_app.core import registry
from platform_app.core.models import User
from platform_app.core.utils import utcnow

bp = Blueprint("auth", __name__)
log = logging.getLogger("platform.auth")


def _safe_next(target):
    if not target:
        return None
    p = urlparse(target)
    return target if not p.scheme and not p.netloc and target.startswith("/") else None


@bp.route("/signup", methods=["GET", "POST"])
def signup():
    if current_user.is_authenticated:
        return redirect(url_for("auth.dashboard"))
    error = None
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        name = request.form.get("name", "").strip()[:120]
        pw = request.form.get("password", "")
        if "@" not in email or len(email) > 255:
            error = "Please enter a valid email."
        elif len(pw) < 8:
            error = "Password must be at least 8 characters."
        elif db.session.execute(db.select(User).filter_by(email=email)).scalar():
            error = "An account with that email already exists."
        else:
            from platform_app.core.workspaces import ensure_default_workspace, set_membership
            user = User(email=email, name=name or email.split("@")[0])
            user.set_password(pw)
            db.session.add(user)
            set_membership(user, ensure_default_workspace(), "viewer")  # new accounts start as viewers
            db.session.commit()
            log.info("user signed up", extra={"user_id": user.id, "role": "viewer"})
            from platform_app.core.jobs import enqueue
            enqueue("welcome_email", user_id=user.id)
            session.pop("workspace_id", None)
            login_user(user)
            flash("Welcome! Your account is ready.", "success")
            return redirect(url_for("auth.dashboard"))
    return render_template("auth/signup.html", error=error), (400 if error else 200)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("auth.dashboard"))
    error = None
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = db.session.execute(db.select(User).filter_by(email=email)).scalar()
        if user and user.is_active and user.check_password(request.form.get("password", "")):
            session.pop("workspace_id", None)  # start in the user's first workspace
            login_user(user, remember=bool(request.form.get("remember")))
            user.last_login_at = utcnow()
            db.session.commit()
            log.info("login ok", extra={"user_id": user.id})
            return redirect(_safe_next(request.args.get("next")) or url_for("auth.dashboard"))
        log.warning("login failed", extra={"email": email})
        error = "Invalid email or password."
    return render_template("auth/login.html", error=error), (401 if error else 200)


@bp.post("/logout")
def logout():
    logout_user()
    session.pop("workspace_id", None)
    flash("You have been signed out.", "success")
    return redirect(current_app.jinja_env.globals["home_url"]())


@bp.route("/forgot", methods=["GET", "POST"])
def forgot():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = db.session.execute(db.select(User).filter_by(email=email)).scalar()
        if user:
            link = url_for("auth.reset", token=user.get_reset_token(), _external=True)
            # No email provider wired up: the reset link is logged to the console instead.
            log.warning("PASSWORD RESET LINK (dev: would be emailed)",
                        extra={"user_id": user.id, "email": user.email, "reset_link": link})
            print(f"[password-reset] {user.email}: {link}", flush=True)
        flash("If that email has an account, a reset link has been sent.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/forgot.html")


@bp.route("/reset/<token>", methods=["GET", "POST"])
def reset(token):
    user = User.verify_reset_token(token)
    if user is None:
        flash("That reset link is invalid or has expired.", "error")
        return redirect(url_for("auth.forgot"))
    error = None
    if request.method == "POST":
        pw = request.form.get("password", "")
        if len(pw) < 8:
            error = "Password must be at least 8 characters."
        elif pw != request.form.get("confirm", ""):
            error = "Passwords do not match."
        else:
            user.set_password(pw)
            db.session.commit()
            log.info("password reset", extra={"user_id": user.id})
            flash("Password updated. Please sign in.", "success")
            return redirect(url_for("auth.login"))
    return render_template("auth/reset.html", error=error, token=token)


@bp.get("/dashboard")
@login_required
def dashboard():
    # each app may contribute a card via apps/<name>/__init__.py: dashboard_panel(user) -> HTML
    panels = [Markup(pkg.dashboard_panel(current_user)) for pkg in registry.app_packages(registry.enabled_names())
              if hasattr(pkg, "dashboard_panel")]
    return render_template("auth/dashboard.html", panels=panels)


@bp.post("/dashboard/token")
@login_required
def new_token():
    token = current_user.issue_api_token()
    db.session.commit()
    flash(f"New API token (shown once): {token}", "success")
    return redirect(url_for("auth.dashboard"))


@bp.get("/team")
@requires_role("member")
def team():
    """Members of the current workspace with their roles."""
    from platform_app.core.models import Membership
    from platform_app.core.workspaces import current_workspace
    ws = current_workspace()
    members = db.session.execute(
        db.select(Membership).filter_by(workspace_id=ws.id).join(Membership.user).order_by(User.id)).scalars().all()
    return render_template("auth/team.html", workspace=ws, members=members)


@bp.post("/workspace")
@login_required
def switch_workspace():
    """Make another of the user's workspaces current for this session (pages)."""
    from platform_app.core.workspaces import memberships_of
    wanted = request.form.get("workspace", "").strip()
    m = next((m for m in memberships_of(current_user)
              if wanted and wanted in (str(m.workspace_id), m.workspace.slug)), None)
    if m is None:
        abort(403, description="You are not a member of that workspace.")
    session["workspace_id"] = m.workspace_id
    flash(f"Switched to {m.workspace.name}.", "success")
    return redirect(_safe_next(request.form.get("next")) or url_for("auth.dashboard"))
