"""Brokerage actions shared by pages, the CLI and tests: members, invites, sign-in bookkeeping.

Callers commit. Every function raises ValueError with a message fit to show the user.
"""
from __future__ import annotations

import datetime as dt
import secrets

from platform_app.apps.brokerage import access
from platform_app.apps.brokerage.constants import (
    INVITE_MAX_DAYS,
    INVITE_MAX_USES,
    PIN_HARD_LOCK_AFTER,
    PIN_RESET_HOURS,
    PIN_SOFT_LOCK_AFTER,
    PIN_SOFT_LOCK_MINUTES,
    ROLE_VALUES,
)
from platform_app.apps.brokerage.models.member import BrkInvite, Member
from platform_app.core.extensions import db
from platform_app.core.models import User
from platform_app.core.numbers import parse_finite
from platform_app.core.utils import utcnow
from platform_app.core.workspaces import set_membership

SYNTHETIC_EMAIL_DOMAIN = "phone.brokerage.invalid"  # .invalid never delivers (RFC 2606)


class PhoneInUse(ValueError):
    """create_member: the phone already belongs to a member. Pages a stranger can reach (the join
    link) must not show this message, so they catch this and answer generically."""


def find_member_by_phone(phone_e164: str) -> Member | None:
    ws_id = access.workspace_id()
    if ws_id is None or not phone_e164:
        return None
    return db.session.execute(db.select(Member).filter_by(workspace_id=ws_id, phone_e164=phone_e164)).scalar()


def create_member(*, phone, pin, name, role, company=None, is_manager=False, invite=None, invited_by=None,
                  password=None) -> Member:
    """A new member with its own new core user and a viewer membership in the brokerage workspace.

    `password` is for tests only (sign in through core /login); real members get a random,
    never shown password, so only phone plus PIN signs them in. A member is never attached to an
    existing core user: a PIN must not open an account that has rights elsewhere on the platform.
    The core user's email is random (not derived from the phone), so core login answers and timing
    say nothing about which phones are members."""
    phone_e164 = access.normalize_phone(phone)
    if phone_e164 is None:
        raise ValueError("Enter a valid mobile number, for example (415) 555-0123.")
    problem = access.pin_problem(pin)
    if problem:
        raise ValueError(problem)
    name = (name or "").strip()
    if not name or len(name) > 120:
        raise ValueError("Enter your name (up to 120 characters).")
    if role not in ROLE_VALUES:
        raise ValueError("Pick seller, buyer or broker.")
    company = (company or "").strip()[:160] or None
    ws = access.workspace(create=True)
    if find_member_by_phone(phone_e164) is not None:
        raise PhoneInUse("That phone number already has an account. Sign in instead.")
    email = f"p{secrets.token_hex(12)}@{SYNTHETIC_EMAIL_DOMAIN}"
    user = User(email=email, name=name)
    user.set_password(password or secrets.token_urlsafe(32))
    db.session.add(user)
    db.session.flush()
    set_membership(user, ws, "viewer")
    from platform_app.apps.brokerage.access import random_code, unique_code
    member = Member(workspace_id=ws.id, user_id=user.id, phone_e164=phone_e164, pin_hash=access.hash_pin(pin),
                    display_name=name, company=company, role=role, is_manager=bool(is_manager),
                    handle=unique_code(Member, "handle", lambda: random_code(4)),
                    invite_id=invite.id if invite is not None else None,
                    invited_by_id=invited_by.id if invited_by is not None else None)
    db.session.add(member)
    db.session.flush()
    return member


def set_pin(member: Member, pin: str) -> None:
    problem = access.pin_problem(pin)
    if problem:
        raise ValueError(problem)
    member.pin_hash = access.hash_pin(pin)
    unlock(member)
    # Sign out every other session of this person (core stamps auth_rev into the session).
    member.user.auth_rev = int(member.user.auth_rev or 0) + 1


def unlock(member: Member) -> None:
    member.failed_pins = 0
    member.locked_until = None
    member.hard_locked = False


# --- sign-in bookkeeping ---------------------------------------------------------------------
def lock_state(member: Member, now=None) -> str | None:
    """'hard' or 'soft' while the member may not try a PIN, else None."""
    if member.hard_locked:
        return "hard"
    if member.locked_until is not None and member.locked_until > (now or utcnow()):
        return "soft"
    return None


def record_pin_failure(member: Member, now=None) -> None:
    """Count one wrong PIN in the database itself (UPDATE ... SET failed_pins = failed_pins + 1), so
    parallel requests can never lose a count, then lock on the value the database holds."""
    now = now or utcnow()
    db.session.execute(db.update(Member).where(Member.id == member.id)
                       .values(failed_pins=db.func.coalesce(Member.failed_pins, 0) + 1)
                       .execution_options(synchronize_session=False))
    count = db.session.execute(db.select(Member.failed_pins).where(Member.id == member.id)).scalar() or 0
    values = {"failed_pins": count}
    if count >= PIN_HARD_LOCK_AFTER:
        values["hard_locked"] = True
    elif count % PIN_SOFT_LOCK_AFTER == 0:
        values["locked_until"] = now + dt.timedelta(minutes=PIN_SOFT_LOCK_MINUTES)
    values.pop("failed_pins")
    if values:
        db.session.execute(db.update(Member).where(Member.id == member.id).values(**values)
                           .execution_options(synchronize_session=False))
    db.session.refresh(member, ["failed_pins", "hard_locked", "locked_until"])


def record_login(member: Member) -> None:
    unlock(member)
    member.last_login_at = utcnow()
    member.user.last_login_at = member.last_login_at


def sign_in(member: Member, remember: bool = True) -> None:
    """Start a session for `member` the same way core /login does."""
    from flask import session
    from flask_login import login_user

    from platform_app.core.auth.security import stamp_auth_rev
    session.pop("workspace_id", None)
    login_user(member.user, remember=remember)
    stamp_auth_rev(member.user)
    session["workspace_id"] = member.workspace_id
    access.forget_current_member()


# --- invites --------------------------------------------------------------------------------
def create_invite(*, created_by: Member | None, kind="join", role="", label="", max_uses=1, days=7.0,
                  member: Member | None = None, listing=None) -> tuple[BrkInvite, str]:
    """(invite, raw token). Only the hash is stored, so the raw token is shown once."""
    if kind not in ("join", "pin_reset"):
        raise ValueError("Unknown invite kind.")
    if role not in ("",) + ROLE_VALUES:
        raise ValueError("Pick seller, buyer, broker or let them choose.")
    try:
        max_uses = int(str(max_uses).strip())
    except (TypeError, ValueError):
        raise ValueError(f"Uses must be between 1 and {INVITE_MAX_USES}.") from None
    if not 1 <= max_uses <= INVITE_MAX_USES:
        raise ValueError(f"Uses must be between 1 and {INVITE_MAX_USES}.")
    if kind == "pin_reset":
        if member is None:
            raise ValueError("A PIN reset link needs a member.")
        max_uses, role = 1, ""
        expires = utcnow() + dt.timedelta(hours=PIN_RESET_HOURS)
    else:
        try:
            days = parse_finite(days, min=0.01, max=INVITE_MAX_DAYS, field="days")
        except ValueError:
            raise ValueError(f"Days must be between 1 and {INVITE_MAX_DAYS}.") from None
        expires = utcnow() + dt.timedelta(days=days)
    ws = access.workspace(create=True)
    prefix = access.new_token()[:12]
    token = _invite_token(prefix)
    invite = BrkInvite(workspace_id=ws.id, token_hash=access.token_hash(token), token_prefix=prefix, kind=kind,
                    role=role, label=(label or "").strip()[:120], max_uses=max_uses, expires_at=expires,
                    created_by_id=created_by.id if created_by is not None else None,
                    member_id=member.id if member is not None else None,
                    listing_id=listing.id if listing is not None else None)
    db.session.add(invite)
    db.session.flush()
    return invite, token


def _invite_token(prefix: str) -> str:
    """Raw token = random prefix + HMAC(SECRET_KEY, prefix). The database keeps only the prefix
    and sha256(token), so a copy of the database alone cannot rebuild a link, while a manager's
    page can show an event QR again later (invite_token)."""
    import base64
    import hashlib
    import hmac

    from flask import current_app
    key = str(current_app.config["SECRET_KEY"]).encode()
    mac = hmac.new(key, b"brk-invite:" + prefix.encode(), hashlib.sha256).digest()
    return prefix + base64.urlsafe_b64encode(mac).decode().rstrip("=")[:22]


def invite_token(invite: BrkInvite) -> str | None:
    """The raw token of `invite` for showing its link or QR code again, or None when it cannot
    be rebuilt (for example after SECRET_KEY changed)."""
    token = _invite_token(invite.token_prefix)
    return token if access.token_hash(token) == invite.token_hash else None


def find_invite(token: str, kind: str = "join") -> BrkInvite | None:
    """The usable invite for a raw token, or None (unknown, wrong kind, revoked, used up, expired)."""
    ws_id = access.workspace_id()
    if ws_id is None or not token or len(token) > 100:
        return None
    invite = db.session.execute(
        db.select(BrkInvite).filter_by(workspace_id=ws_id, token_hash=access.token_hash(token), kind=kind)).scalar()
    return invite if invite is not None and invite.usable() else None


def use_invite(invite: BrkInvite) -> bool:
    """Count one use atomically; False when another request took the last use first."""
    result = db.session.execute(
        db.update(BrkInvite)
        .where(BrkInvite.id == invite.id, BrkInvite.uses < BrkInvite.max_uses, BrkInvite.revoked_at.is_(None))
        .values(uses=BrkInvite.uses + 1)
        .execution_options(synchronize_session=False))
    db.session.refresh(invite)
    return result.rowcount == 1
