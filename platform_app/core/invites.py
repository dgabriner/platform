"""Invites: the only way, besides `flask create-user`, to create accounts when SIGNUP_MODE is
"invite" (the default). See models/invite.py."""
import logging
import re
import secrets
from datetime import timedelta

from flask import current_app

from platform_app.core.extensions import db
from platform_app.core.models.invite import INVITE_PREFIX_LEN, Invite, hash_invite_token
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.auth.invites")
SIGNUP_MODES = ("invite", "open")
# Invites never grant owner (Danny). Owner is created via flask create-user / memberships.
INVITE_ROLES = ("viewer", "member", "admin")
_DURATION = re.compile(r"^\s*(\d+)\s*([dhm])\s*$")
MAX_INVITE_AGE = timedelta(days=30)


class InviteError(ValueError):
    pass


def signup_open() -> bool:
    return current_app.config.get("SIGNUP_MODE", "invite") == "open"


def parse_duration(value: str) -> timedelta:
    """'7d', '48h' or '30m' -> timedelta (at most 30 days)."""
    m = _DURATION.match(str(value or ""))
    if not m or int(m.group(1)) <= 0:
        raise InviteError("Expiry must look like 7d, 48h or 30m")
    n, unit = int(m.group(1)), m.group(2)
    delta = {"d": timedelta(days=n), "h": timedelta(hours=n), "m": timedelta(minutes=n)}[unit]
    if delta > MAX_INVITE_AGE:
        raise InviteError("Invites expire after at most 30 days")
    return delta


def create_invite(workspace, role: str, created_by, expires: str = "7d", email: str | None = None):
    """Create an invite and return (invite, token). The token is not stored; show it once.
    `created_by` must be an owner of `workspace` (None only from the CLI)."""
    from platform_app.core.workspaces import membership, normalize_role
    if workspace is None:
        raise InviteError("Pick a workspace")
    try:
        role = normalize_role(role)
    except ValueError:
        raise InviteError(f"Role must be one of {', '.join(INVITE_ROLES)}") from None
    if role == "owner" or role not in INVITE_ROLES:
        raise InviteError("Invites cannot grant the owner role; use admin, member or viewer")
    if created_by is not None:
        m = membership(created_by, workspace)
        if m is None or m.role != "owner":
            raise InviteError(f"Only owners of {workspace.slug!r} can invite to it")
    email = (email or "").strip().lower() or None
    if email is not None and ("@" not in email or len(email) > 255):
        raise InviteError("Please enter a valid email")
    token = secrets.token_urlsafe(32)
    inv = Invite(token_hash=hash_invite_token(token), prefix=token[:INVITE_PREFIX_LEN], workspace=workspace,
                 role=role, email=email, created_by=created_by, expires_at=utcnow() + parse_duration(expires))
    db.session.add(inv)
    db.session.flush()
    log.info("invite created", extra={"invite_id": inv.id, "workspace_id": workspace.id, "role": role})
    return inv, token


def usable_invite(token: str):
    """(invite, problem): problem is None, "unknown", "used", "revoked", "expired" or
    "owner_role" (legacy invite that would grant owner; refused so pre-rule rows cannot elevate)."""
    inv = Invite.find(token)
    if inv is None:
        return None, "unknown"
    if inv.role == "owner" or inv.role not in INVITE_ROLES:
        return inv, "owner_role"
    status = inv.status
    return inv, (None if status == "open" else status)


def consume_invite(inv: Invite, user) -> bool:
    """Mark the invite used by `user` and grant the membership. Single use even under races: the
    UPDATE only matches an unused, unrevoked, unexpired row. Returns False if it was already used.
    Refuses invites whose role is owner (or otherwise not in INVITE_ROLES) so rows created before
    the no-owner rule cannot grant owner. The caller commits."""
    from platform_app.core.workspaces import membership, role_at_least, set_membership
    if inv.role == "owner" or inv.role not in INVITE_ROLES:
        raise InviteError(
            "This invite would grant owner, which is not allowed. "
            "Ask the workspace owner for a new invite with admin, member or viewer")
    now = utcnow()
    res = db.session.execute(
        db.update(Invite)
        .where(Invite.id == inv.id, Invite.used_at.is_(None), Invite.revoked_at.is_(None), Invite.expires_at > now)
        .values(used_at=now, used_by_id=user.id)
        .execution_options(synchronize_session=False))
    if res.rowcount != 1:
        return False
    db.session.refresh(inv)
    current = membership(user, inv.workspace)
    if current is None or not role_at_least(current.role, inv.role):  # never downgrade
        set_membership(user, inv.workspace, inv.role)
    log.info("invite accepted", extra={"invite_id": inv.id, "user_id": user.id, "workspace_id": inv.workspace_id})
    return True


def revoke_invite(inv: Invite) -> None:
    if inv.revoked_at is None and inv.used_at is None:
        inv.revoked_at = utcnow()
