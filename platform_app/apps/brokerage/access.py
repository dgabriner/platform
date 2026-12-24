"""Shared brokerage helpers: the brokerage workspace, phones, PINs, tokens, anonymity checks,
the signed-in member and the page decorators.

Every brokerage query filters on `workspace_id()` (the one `brokerage` workspace), never on the
request's current workspace: a member who also belongs to other workspaces still only ever
sees brokerage rows here.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from functools import wraps

from flask import abort, current_app, has_request_context, redirect, render_template, request, url_for
from flask_login import current_user
from werkzeug.security import check_password_hash, generate_password_hash

from platform_app.apps.brokerage.constants import WORKSPACE_NAME, WORKSPACE_SLUG
from platform_app.core.extensions import db
from platform_app.core.models.workspace import Workspace

_MEMBER_KEY = "brokerage.member"
HANDLE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"  # no 0/O, 1/I: easy to read aloud


# --- the brokerage workspace ------------------------------------------------------------
def workspace(create: bool = False) -> Workspace | None:
    ws = db.session.execute(db.select(Workspace).filter_by(slug=WORKSPACE_SLUG)).scalar()
    if ws is None and create:
        ws = Workspace(slug=WORKSPACE_SLUG, name=WORKSPACE_NAME)
        db.session.add(ws)
        db.session.flush()
    return ws


def workspace_id(create: bool = False) -> int | None:
    ws = workspace(create=create)
    return ws.id if ws is not None else None


def scoped(model):
    """select(model) limited to the brokerage workspace (matches nothing if it does not exist)."""
    ws_id = workspace_id()
    stmt = db.select(model)
    return stmt.where(model.workspace_id == ws_id) if ws_id is not None else stmt.where(db.false())


ID_MAX = 2**31 - 1  # largest INTEGER id on SQLite and Postgres; bigger route ids are simply not found


def valid_id(item_id) -> bool:
    return isinstance(item_id, int) and not isinstance(item_id, bool) and 1 <= item_id <= ID_MAX


def get_or_404(model, item_id):
    if not valid_id(item_id):
        abort(404)
    obj = db.session.get(model, item_id)
    if obj is None or obj.workspace_id != workspace_id():
        abort(404)
    return obj


# --- phones ------------------------------------------------------------------------------
def normalize_phone(raw) -> str | None:
    """E.164 (+14155550100) from what people type, or None. Ten digits are a US/Canada number;
    eleven starting with 1 too; anything else needs a leading + and 8 to 15 digits."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or len(text) > 40 or not re.fullmatch(r"[+\d\s().\-]+", text):
        return None
    digits = re.sub(r"\D", "", text)
    if text.startswith("+"):
        if digits.startswith("1"):
            return _nanp(digits[1:])
        return "+" + digits if 8 <= len(digits) <= 15 and digits[0] != "0" else None
    if len(digits) == 10:
        return _nanp(digits)
    if len(digits) == 11 and digits.startswith("1"):
        return _nanp(digits[1:])
    return None


def _nanp(ten: str) -> str | None:
    # North American numbers: area code and exchange never start with 0 or 1.
    if len(ten) != 10 or ten[0] in "01" or ten[3] in "01":
        return None
    return "+1" + ten


def format_phone(e164: str | None) -> str:
    if not e164:
        return ""
    if e164.startswith("+1") and len(e164) == 12:
        d = e164[2:]
        return f"({d[:3]}) {d[3:6]}-{d[6:]}"
    return e164


def sms_href(e164: str, body: str) -> str:
    """An sms: link that opens the phone's own messaging app with `body` filled in. The `?&body`
    form works on both iOS and Android."""
    from urllib.parse import quote
    return f"sms:{e164}?&body={quote(body, safe='')}"


# --- PINs --------------------------------------------------------------------------------
WEAK_PINS = {"0000", "1111", "1234", "1212", "2580", "6969", "1004", "2000", "4321", "123456",
             "654321", "121212", "112233", "000000", "111111", "123123"}


def pin_problem(pin, confirm=None) -> str | None:
    """Why `pin` cannot be used, or None when it is fine."""
    pin = (pin or "").strip()
    if not re.fullmatch(r"\d{4,6}", pin):
        return "Your PIN must be 4 to 6 digits."
    if confirm is not None and pin != (confirm or "").strip():
        return "The two PINs do not match."
    if len(set(pin)) == 1 or pin in WEAK_PINS or _is_run(pin):
        return "That PIN is too easy to guess. Pick digits that are not in order or repeated."
    return None


def _is_run(pin: str) -> bool:
    steps = {int(b) - int(a) for a, b in zip(pin, pin[1:])}
    return steps in ({1}, {-1})


def hash_pin(pin: str) -> str:
    method = current_app.config.get("PASSWORD_HASH_METHOD", "scrypt:32768:8:1")
    return generate_password_hash(pin.strip(), method=method)


def check_pin(member, pin) -> bool:
    return bool(member and member.pin_hash) and check_password_hash(member.pin_hash, (pin or "").strip())


# --- random codes and tokens -------------------------------------------------------------
def random_code(n: int) -> str:
    return "".join(secrets.choice(HANDLE_ALPHABET) for _ in range(n))


def new_token() -> str:
    return secrets.token_urlsafe(24)


def token_hash(token: str) -> str:
    return hashlib.sha256((token or "").encode()).hexdigest()


def unique_code(model, column: str, make, tries: int = 20) -> str:
    """A value from make() not yet used in `column` of the brokerage workspace."""
    ws_id = workspace_id(create=True)
    col = getattr(model, column)
    for _ in range(tries):
        value = make()
        taken = db.session.execute(db.select(model.id).where(model.workspace_id == ws_id, col == value)).first()
        if not taken:
            return value
    raise RuntimeError(f"could not find a free {model.__name__}.{column}")


# --- anonymity -----------------------------------------------------------------------------
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# Ten or more digits joined only by spaces, dots, dashes or brackets (a phone number), with an
# optional leading +. Dates (8 digits), sizes with commas (50,000) and money ($1,200,000) pass.
_PHONE_RE = re.compile(r"\+?\(?\d(?:[\s.\-()]{0,3}\d){9,}")


def contact_info_in(text) -> str | None:
    """'email' or 'phone' when `text` carries contact details, else None."""
    text = text or ""
    if _EMAIL_RE.search(text):
        return "email"
    if _PHONE_RE.search(text):
        return "phone"
    return None


CONTACT_INFO_ERROR = ("Keep phone numbers and email addresses out until both sides agree to share "
                      "identities. That is what keeps the marketplace anonymous.")


# --- the signed-in member ------------------------------------------------------------------
def current_member():
    """The signed-in user's brokerage Member, or None. Cached per request (not in `g`, which
    tests reuse across requests)."""
    if not has_request_context():
        return None
    env = request.environ
    if _MEMBER_KEY not in env:
        member = None
        if current_user.is_authenticated and not getattr(current_user, "is_service_account", False):
            from platform_app.apps.brokerage.models.member import Member
            ws_id = workspace_id()
            if ws_id is not None:
                member = db.session.execute(
                    db.select(Member).filter_by(user_id=current_user.id, workspace_id=ws_id)).scalar()
        env[_MEMBER_KEY] = member
    return env[_MEMBER_KEY]


def forget_current_member() -> None:
    request.environ.pop(_MEMBER_KEY, None)


def _gate(roles=(), manager=False):
    """Signed-out visitors go to the brokerage sign-in; signed-in non-members get the
    not-a-member page (403); disabled members are signed out; wrong role or not a manager: 403."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return redirect(url_for("brokerage.login", next=request.full_path.rstrip("?")))
            member = current_member()
            if member is None:
                return render_template("brokerage/not_member.html"), 403
            if not member.is_active_member:
                from flask_login import logout_user
                logout_user()
                return redirect(url_for("brokerage.login"))
            if manager and not member.is_manager:
                abort(403)
            if roles and member.role not in roles and not member.is_manager:
                abort(403)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def has_core_rights(user) -> bool:
    """True for a core user who belongs to any workspace besides the brokerage one (for example the
    platform owner). Such accounts never sign in with a PIN and no brokerage manager may act on them:
    a 4 to 6 digit PIN must never open /admin or another workspace."""
    if user is None:
        return False
    from platform_app.core.models.workspace import Membership
    ws_id = workspace_id()
    return db.session.execute(
        db.select(Membership.id).where(Membership.user_id == user.id, Membership.workspace_id != ws_id).limit(1)
    ).first() is not None


def member_required(fn):
    return _gate()(fn)


def role_required(*roles):
    """Members with one of `roles` (managers always pass)."""
    return _gate(roles=roles)


def manager_required(fn):
    return _gate(manager=True)(fn)


# --- in-app notifications --------------------------------------------------------------------
def notify(member, title: str, body: str = "", url: str | None = None) -> None:
    """Core in-app notification for `member` (kind 'brokerage'). Never an outside send."""
    from platform_app.core.models.alert import Notification
    db.session.add(Notification(user_id=member.user_id, workspace_id=member.workspace_id, kind="brokerage",
                                title=title[:200], body=body or "", url=url))
