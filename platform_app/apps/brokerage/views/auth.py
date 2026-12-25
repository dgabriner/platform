"""Sign in with phone and PIN, sign out, join from an invite link (QR), PIN reset link, Me.

Every sign-in failure answers with one text (LOGIN_ERROR), so the page never tells whether a
phone has an account, is disabled or is locked. An unknown phone still pays for one PIN hash
check (against a dummy hash), so the answer time does not tell either. Lockout lives in the
database (services.lock_state / record_pin_failure); the in-process limiter of core auth adds a
per-IP brake on top of it.

Join and PIN reset pages carry their secret token in the URL: they answer with
Referrer-Policy: no-referrer and Cache-Control: no-store. Joining with a phone that is already a
member answers JOIN_REFUSED (a 400, like any other join error), which never says it is a member.
"""
from __future__ import annotations

import secrets
from types import SimpleNamespace
from urllib.parse import urlparse

from flask import current_app, flash, redirect, render_template, request, session, url_for
from flask_login import login_user, logout_user

from platform_app.apps.brokerage import access, services
from platform_app.apps.brokerage.access import member_required
from platform_app.apps.brokerage.constants import ROLE_VALUES
from platform_app.apps.brokerage.models.listing import Share
from platform_app.apps.brokerage.views import bp
from platform_app.core.auth import rate_limit
from platform_app.core.auth.security import stamp_auth_rev
from platform_app.core.extensions import db

LOGIN_ERROR = ("That phone and PIN do not match, or the account is paused after too many tries. "
               "Wait 15 minutes or ask a manager.")
JOIN_CLOSED = "This invite link no longer works. Ask your broker or manager for a new one."
# A join link can reach a stranger, so a phone that is already a member gets this, never a "has an account".
JOIN_REFUSED = ("We could not set up an account with these details. Check your number and try again, "
                "or ask the person who invited you.")
PIN_LINK_CLOSED = "This PIN link no longer works. Ask a manager for a new one."
TOO_MANY_PINS = "Too many wrong PINs. Wait 15 minutes or ask a manager."
NAME_ERROR = "Enter your name (up to 120 characters)."
COMPANY_ERROR = "Company can be up to 160 characters."

_TOKEN_ENDPOINTS = frozenset({"brokerage.join", "brokerage.pin_reset"})
_DUMMY_HASHES: dict[str, str] = {}


@bp.after_request
def _token_page_headers(resp):
    """The token is in the URL: never send it on as a Referer, never keep the page in a cache."""
    if request.endpoint in _TOKEN_ENDPOINTS:
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cache-Control"] = "no-store"
    return resp


# --- helpers -------------------------------------------------------------------------------
def _safe_next(target) -> str | None:
    """`target` when it is a path on this site ("/brokerage/deals?region=ERCOT"), else None.
    Refuses schemes, hosts, "//" (protocol relative), backslashes (browsers read them as "/")
    and spaces or control characters (browsers strip some of them, which can make "//")."""
    if not target or not isinstance(target, str) or len(target) > 500:
        return None
    if not target.startswith("/") or "//" in target or "\\" in target:
        return None
    if any(ord(ch) < 33 or ord(ch) == 127 for ch in target):
        return None
    parts = urlparse(target)
    if parts.scheme or parts.netloc:
        return None
    return target


def _limit_key(phone_e164: str | None, raw: str) -> str:
    return "brk:" + (phone_e164 or (raw or "").strip()[:40])


def _dummy_member():
    """Stands in for a member when the phone is unknown, so that path costs one real hash check.
    The hash is made once per process (per hash method) from a random throwaway PIN."""
    method = current_app.config.get("PASSWORD_HASH_METHOD", "scrypt:32768:8:1")
    if method not in _DUMMY_HASHES:
        _DUMMY_HASHES[method] = access.hash_pin(secrets.token_hex(8))
    return SimpleNamespace(pin_hash=_DUMMY_HASHES[method])


def _can_sign_in(member) -> bool:
    return (member is not None and member.is_active_member and member.user is not None
            and member.user.is_active and not access.has_core_rights(member.user))


def _closed(message: str):
    return render_template("brokerage/auth/join_closed.html", message=message), 404


# --- sign in / out ---------------------------------------------------------------------------
@bp.route("/login", methods=["GET", "POST"])
def login():
    signed_in = access.current_member()
    if signed_in is not None and signed_in.is_active_member:
        return redirect(url_for("brokerage.home"))
    nxt = _safe_next(request.args.get("next") or request.form.get("next"))
    ctx = {"next": nxt, "phone": "", "remember": True, "error": None}
    if request.method != "POST":
        return render_template("brokerage/auth/login.html", **ctx)

    raw = (request.form.get("phone") or "")[:40]
    pin = request.form.get("pin") or ""
    remember = bool(request.form.get("remember"))
    ctx.update(phone=raw, remember=remember, error=LOGIN_ERROR)
    phone = access.normalize_phone(raw)
    key, ip = _limit_key(phone, raw), request.remote_addr
    if rate_limit.is_password_rate_limited(key, ip):
        return render_template("brokerage/auth/login.html", **ctx), 429

    member = services.find_member_by_phone(phone) if phone else None
    if not _can_sign_in(member) or services.lock_state(member):
        # Unknown, disabled or locked: never check (or count) the real PIN, but spend the same
        # time on a hash so the answer does not tell which one it was.
        access.check_pin(_dummy_member(), pin)
        rate_limit.record_password_failure(key, ip)
        return render_template("brokerage/auth/login.html", **ctx), 401
    if not access.check_pin(member, pin):
        services.record_pin_failure(member)
        db.session.commit()
        rate_limit.record_password_failure(key, ip)
        return render_template("brokerage/auth/login.html", **ctx), 401

    rate_limit.clear_password_failures(key, ip)
    services.record_login(member)
    services.sign_in(member, remember=remember)
    db.session.commit()
    return redirect(nxt or url_for("brokerage.home"))


@bp.post("/logout")
def logout():
    logout_user()
    session.pop("workspace_id", None)
    access.forget_current_member()
    flash("Signed out.", "success")
    return redirect(url_for("brokerage.login"))


# --- join from an invite ---------------------------------------------------------------------
def _join_errors(form: dict, pin: str, confirm: str) -> dict:
    errors = {}
    if not form["name"] or len(form["name"]) > 120:
        errors["name"] = NAME_ERROR
    if access.normalize_phone(form["phone"]) is None:
        errors["phone"] = "Enter a valid mobile number, for example (415) 555-0123."
    problem = access.pin_problem(pin, confirm)
    if problem:
        errors["pin"] = problem
    if len(form["company"]) > 160:
        errors["company"] = COMPANY_ERROR
    if form["role"] not in ROLE_VALUES:
        errors["role"] = "Pick seller, buyer or broker."
    if not form["agree"]:
        errors["agree"] = "Please agree to keep deal information confidential."
    return errors


@bp.route("/join/<token>", methods=["GET", "POST"])
def join(token):
    invite = services.find_invite(token, "join")
    if invite is None:
        return _closed(JOIN_CLOSED)
    signed_in = access.current_member()
    if signed_in is not None and signed_in.is_active_member:
        return render_template("brokerage/auth/join.html", already=True, invite=invite)

    form = {"name": "", "phone": "", "company": "", "role": invite.role or "", "agree": False}
    errors: dict = {}
    limit_key = "brkjoin:" + invite.token_prefix
    if request.method == "POST" and rate_limit.is_password_rate_limited(limit_key, request.remote_addr):
        inviter = invite.created_by.display_name if invite.created_by is not None else None
        return render_template("brokerage/auth/join.html", already=False, invite=invite, inviter=inviter, form=form,
                               errors={"form": "Too many tries. Wait a few minutes and try again."}), 429
    if request.method == "POST":
        form = {k: (request.form.get(k) or "").strip() for k in ("name", "phone", "company", "role")}
        form["agree"] = bool(request.form.get("agree"))
        if invite.role:
            form["role"] = invite.role  # a preset role wins over anything posted
        pin, confirm = request.form.get("pin") or "", request.form.get("confirm") or ""
        errors = _join_errors(form, pin, confirm)
        if not errors:
            try:
                member = services.create_member(phone=form["phone"], pin=pin, name=form["name"], role=form["role"],
                                                company=form["company"], invite=invite,
                                                invited_by=invite.created_by)
            except ValueError as exc:
                db.session.rollback()
                errors["form"] = JOIN_REFUSED if isinstance(exc, services.PhoneInUse) else str(exc)
                rate_limit.record_password_failure(limit_key, request.remote_addr)
            else:
                if not services.use_invite(invite):
                    db.session.rollback()
                    return _closed(JOIN_CLOSED)
                db.session.execute(
                    db.update(Share)
                    .where(Share.workspace_id == access.workspace_id(), Share.invite_id == invite.id,
                           Share.to_member_id.is_(None))
                    .values(to_member_id=member.id)
                    .execution_options(synchronize_session=False))
                listing_ref = invite.listing.ref if invite.listing_id and invite.listing is not None else None
                services.sign_in(member)
                db.session.commit()
                flash(f"Welcome! You are {member.public_label} to everyone else.", "success")
                if listing_ref:
                    return redirect(url_for("brokerage.deal", ref=listing_ref))
                return redirect(url_for("brokerage.home"))
    inviter = invite.created_by.display_name if invite.created_by is not None else None
    return (render_template("brokerage/auth/join.html", already=False, invite=invite, inviter=inviter,
                            form=form, errors=errors),
            400 if errors else 200)


# --- PIN reset link --------------------------------------------------------------------------
@bp.route("/pin/<token>", methods=["GET", "POST"])
def pin_reset(token):
    invite = services.find_invite(token, "pin_reset")
    target = invite.member if invite is not None and invite.member_id is not None else None
    if not _can_sign_in(target) or target.workspace_id != invite.workspace_id:
        return _closed(PIN_LINK_CLOSED)
    error = None
    if request.method == "POST":
        pin = request.form.get("pin") or ""
        error = access.pin_problem(pin, request.form.get("confirm") or "")
        if error is None:
            try:
                services.set_pin(target, pin)
            except ValueError as exc:
                error = str(exc)
        if error is None:
            if not services.use_invite(invite):
                db.session.rollback()
                return _closed(PIN_LINK_CLOSED)
            services.record_login(target)
            services.sign_in(target)
            db.session.commit()
            flash("Your new PIN is set.", "success")
            return redirect(url_for("brokerage.home"))
    return (render_template("brokerage/auth/pin_reset.html", last4=target.phone_e164[-4:], error=error),
            400 if error else 200)


# --- Me --------------------------------------------------------------------------------------
def _save_profile(member, form: dict, errors: dict) -> bool:
    form["name"] = (request.form.get("name") or "").strip()
    form["company"] = (request.form.get("company") or "").strip()
    if not form["name"] or len(form["name"]) > 120:
        errors["name"] = NAME_ERROR
    if len(form["company"]) > 160:
        errors["company"] = COMPANY_ERROR
    if errors:
        return False
    member.display_name = form["name"]
    member.company = form["company"] or None
    member.user.name = form["name"]
    db.session.commit()
    flash("Saved.", "success")
    return True


def _change_pin(member, errors: dict) -> int | None:
    """None when the PIN changed, else the HTTP status for the error page."""
    key, ip = _limit_key(member.phone_e164, ""), request.remote_addr
    if services.lock_state(member) or rate_limit.is_password_rate_limited(key, ip):
        errors["current"] = TOO_MANY_PINS
        return 429
    if not access.check_pin(member, request.form.get("current") or ""):
        services.record_pin_failure(member)
        db.session.commit()
        rate_limit.record_password_failure(key, ip)
        errors["current"] = "That is not your current PIN."
        return 400
    new = request.form.get("pin") or ""
    problem = access.pin_problem(new, request.form.get("confirm") or "")
    if problem:
        errors["pin"] = problem
        return 400
    rate_limit.clear_password_failures(key, ip)
    services.set_pin(member, new)  # bumps auth_rev: every other session of this person ends
    db.session.commit()
    # get_id() carries auth_rev: re-issue this browser's session (and its remember cookie, if it
    # had one) so only the other sessions are signed out.
    remember = current_app.config.get("REMEMBER_COOKIE_NAME", "remember_token") in request.cookies
    login_user(member.user, remember=remember)
    stamp_auth_rev(member.user)
    flash("PIN changed. Any other phone signed in to this account is signed out.", "success")
    return None


@bp.route("/me", methods=["GET", "POST"])
@member_required
def me():
    member = access.current_member()
    form = {"name": member.display_name, "company": member.company or ""}
    errors: dict = {}
    open_form, status = None, 200
    if request.method == "POST":
        action = request.form.get("action")
        if action == "profile":
            if _save_profile(member, form, errors):
                return redirect(url_for("brokerage.me"))
            open_form, status = "profile", 400
        elif action == "pin":
            status = _change_pin(member, errors)
            if status is None:
                return redirect(url_for("brokerage.me"))
            open_form = "pin"
        else:
            errors["form"] = "Something went wrong. Reload the page and try again."
            status = 400
    from platform_app.apps.brokerage import about
    return render_template("brokerage/auth/me.html", member=member, form=form, errors=errors,
                           open_form=open_form, about=about), status
