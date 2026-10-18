import logging
from urllib.parse import urlparse

from markupsafe import Markup
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_user, logout_user

from platform_app.core.auth.decorators import login_required, requires_role
from platform_app.core.extensions import db
from platform_app.core.home_cards import home_cards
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
    from platform_app.core.invites import signup_open
    if not signup_open():  # SIGNUP_MODE=invite: accounts come from invites or `flask create-user`
        abort(404)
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
            from platform_app.core.auth.security import stamp_auth_rev
            stamp_auth_rev(user)
            flash("Welcome! Your account is ready.", "success")
            return redirect(url_for("auth.dashboard"))
    return render_template("auth/signup.html", error=error), (400 if error else 200)



@bp.after_request
def _invite_referrer_policy(resp):
    """Invite links carry a secret token; never leak it via Referer on outbound clicks."""
    if request.path.startswith("/invite/"):
        resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


_INVITE_PROBLEMS = {
    "unknown": ("This invite link is not valid.", 404),
    "used": ("This invite has already been used.", 410),
    "revoked": ("This invite was withdrawn.", 410),
    "expired": ("This invite has expired. Ask the workspace owner for a new one.", 410),
    "owner_role": (
        "This invite would grant owner, which is not allowed. "
        "Ask the workspace owner for a new invite with admin, member or viewer.",
        403,
    ),
}


@bp.route("/invite/<token>", methods=["GET", "POST"])
def accept_invite(token):
    """Single-use invite: signed out, it creates the account; signed in, it adds the workspace."""
    from platform_app.core.invites import InviteError, consume_invite, usable_invite
    inv, problem = usable_invite(token)
    if problem:
        message, status = _INVITE_PROBLEMS[problem]
        return render_template("auth/invite.html", invite=None, problem=message), status
    ctx = {"invite": inv, "problem": None, "error": None}
    signed_in = current_user.is_authenticated and not getattr(current_user, "is_service_account", False)
    if signed_in and inv.email and inv.email != current_user.email:
        ctx["problem"] = f"This invite is for {inv.email}. Sign out and open the link again."
        return render_template("auth/invite.html", **ctx), 403
    if request.method != "POST":
        return render_template("auth/invite.html", **ctx)
    if signed_in:
        user = current_user._get_current_object()
    else:
        email = (inv.email or request.form.get("email", "")).strip().lower()
        name = request.form.get("name", "").strip()[:120]
        pw = request.form.get("password", "")
        if "@" not in email or len(email) > 255:
            ctx["error"] = "Please enter a valid email."
        elif len(pw) < 8:
            ctx["error"] = "Password must be at least 8 characters."
        elif db.session.execute(db.select(User).filter_by(email=email)).scalar():
            ctx["error"] = "An account with that email already exists. Sign in, then open the link again."
        if ctx["error"]:
            return render_template("auth/invite.html", **ctx), 400
        user = User(email=email, name=name or email.split("@")[0])
        user.set_password(pw)
        db.session.add(user)
        db.session.flush()
    try:
        ok = consume_invite(inv, user)
    except InviteError as exc:
        db.session.rollback()
        ctx["error"] = str(exc)
        return render_template("auth/invite.html", **ctx), 403
    if not ok:
        db.session.rollback()
        message, status = _INVITE_PROBLEMS["used"]
        return render_template("auth/invite.html", invite=None, problem=message), status
    db.session.commit()
    session["workspace_id"] = inv.workspace_id
    if not signed_in:
        log.info("user joined by invite", extra={"user_id": user.id, "invite_id": inv.id})
        from platform_app.core.jobs import enqueue
        enqueue("welcome_email", user_id=user.id)
        login_user(user)
        from platform_app.core.auth.security import stamp_auth_rev
        stamp_auth_rev(user)
    flash(f"You joined {inv.workspace.name} as {inv.role}.", "success")
    return redirect(url_for("auth.dashboard"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    from platform_app.core.auth import rate_limit as pw_limit
    if current_user.is_authenticated:
        return redirect(url_for("auth.dashboard"))
    error = None
    status = 200
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        ip = request.remote_addr
        if pw_limit.is_password_rate_limited(email, ip):
            log.warning("login rate limited", extra={"email": email})
            error = "Too many failed login attempts; try again later."
            return render_template("auth/login.html", error=error), 429
        user = db.session.execute(db.select(User).filter_by(email=email)).scalar()
        if user and user.is_active and user.check_password(request.form.get("password", "")):
            pw_limit.clear_password_failures(email, ip)
            session.pop("workspace_id", None)  # start in the user's first workspace
            login_user(user, remember=bool(request.form.get("remember")))
            from platform_app.core.auth.security import stamp_auth_rev
            stamp_auth_rev(user)
            user.last_login_at = utcnow()
            db.session.commit()
            log.info("login ok", extra={"user_id": user.id})
            return redirect(_safe_next(request.args.get("next")) or url_for("auth.dashboard"))
        pw_limit.record_password_failure(email, ip)
        log.warning("login failed", extra={"email": email})
        error = "Invalid email or password."
        status = 401
    return render_template("auth/login.html", error=error), status


@bp.post("/logout")
def logout():
    logout_user()
    session.pop("workspace_id", None)
    flash("You have been signed out.", "success")
    return redirect(current_app.jinja_env.globals["home_url"]())


def _deliver_reset(user) -> None:
    """Record a reset request without putting the token in the JSON log.

    There is no mailer. Development and testing print the link to the process
    output so a local box and the reset test can still use it. That print is not
    the JSON log. Staging and production do not print it.
    """
    log.info("password reset requested", extra={"user_id": user.id})
    if current_app.config.get("ENV_NAME") in ("development", "testing"):
        link = url_for("auth.reset", token=user.get_reset_token(), _external=True)
        print(f"[password-reset] {user.email}: {link}", flush=True)


@bp.route("/forgot", methods=["GET", "POST"])
def forgot():
    from platform_app.core.auth import rate_limit as pw_limit
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        ip = request.remote_addr
        if pw_limit.is_password_rate_limited(email, ip):
            log.warning("password reset rate limited")
            return render_template("auth/forgot.html",
                                   error="Too many attempts. Try again later."), 429
        # Count every request, including unknown emails, so the form cannot be used to spray.
        pw_limit.record_password_failure(email, ip)
        user = db.session.execute(db.select(User).filter_by(email=email)).scalar()
        if user and user.is_active:
            _deliver_reset(user)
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
            user.change_password(pw)
            db.session.commit()
            log.info("password reset", extra={"user_id": user.id})
            flash("Password updated. Please sign in.", "success")
            return redirect(url_for("auth.login"))
    return render_template("auth/reset.html", error=error, token=token)


@bp.get("/dashboard")
@login_required
def dashboard():
    # each app may contribute a card via apps/<name>/__init__.py: dashboard_panel(user) -> HTML
    from platform_app.core.auth.settings import hidden_apps_for
    hidden = hidden_apps_for(current_user)
    panels = [Markup(pkg.dashboard_panel(current_user))
              for name in registry.enabled_names() if name not in hidden
              for pkg in registry.app_packages([name]) if hasattr(pkg, "dashboard_panel")]
    return render_template("auth/dashboard.html", panels=panels, cards=home_cards(current_user))


@bp.post("/dashboard/token")
@login_required
def new_token():
    """Issue a scoped hdbt_ token pinned to the current workspace (not a legacy hdb_ token)."""
    from platform_app.core.auth.tokens import TokenError, issue_token
    from platform_app.core.workspaces import current_workspace, current_role, role_at_least
    ws = current_workspace()
    if ws is None:
        flash("Join a workspace before creating an API token.", "error")
        return redirect(url_for("auth.dashboard"))
    role = current_role() or "viewer"
    scopes = ["*:*"] if role_at_least(role, "member") else ["*:read"]
    try:
        _tok, plaintext = issue_token(
            scopes=scopes, expires="30d", user=current_user._get_current_object(),
            workspace=ws, name="dashboard", created_by=current_user._get_current_object())
        db.session.commit()
    except TokenError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for("auth.dashboard"))
    flash(f"New API token (shown once): {plaintext}", "success")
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
