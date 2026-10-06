import logging
import threading
import time

from flask import request
from flask_login import current_user
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate

from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import login_required, requires_role, requires_scope, token_allowed
from platform_app.core.extensions import db
from platform_app.core.models import Membership, User
from platform_app.core import workspaces as ws

blp = Blueprint("auth_api", __name__, url_prefix="/api/v1", description="Authentication & users")
log = logging.getLogger("platform.auth.token_endpoint")

# In-process failed-password limiter for POST /auth/token (per IP + email). See docs.
_FAIL_LOCK = threading.Lock()
_FAIL_ATTEMPTS: dict[str, list[float]] = {}
FAIL_LIMIT = 5
FAIL_WINDOW_SECONDS = 300.0


class TokenRequestSchema(Schema):
    email = fields.Email(required=True)
    password = fields.String(required=True, load_only=True, validate=validate.Length(min=1))
    workspace = fields.String(load_default=None,
                              metadata={"description": "Workspace slug or id (default: first membership)"})
    scopes = fields.List(fields.String(), load_default=None,
                         metadata={"description": "Scopes to grant; default is capped by the user's role"})
    expires = fields.String(load_default="30d",
                            metadata={"description": "Expiry like 30d or 12h (required; 'never' is refused)"})


class TokenSchema(Schema):
    token = fields.String()
    token_type = fields.String()
    workspace = fields.String()
    scopes = fields.List(fields.String())
    expires_at = fields.String(allow_none=True)


class WorkspaceMembershipSchema(Schema):
    id = fields.Integer(attribute="workspace_id")
    slug = fields.String(attribute="workspace.slug")
    name = fields.String(attribute="workspace.name")
    role = fields.String()


class UserSchema(Schema):
    id = fields.Integer(dump_only=True)
    email = fields.Email()
    name = fields.String()
    role = fields.Function(lambda u: ws.role_of(u, ws.current_workspace_id()), allow_none=True,
                           metadata={"description": "Role in the current workspace"})
    active = fields.Boolean()
    created_at = fields.DateTime()
    last_login_at = fields.DateTime(allow_none=True)


def _fail_key(email: str) -> str:
    return f"{request.remote_addr or '?'}|{(email or '').lower()}"


def _password_rate_limited(email: str) -> bool:
    now = time.monotonic()
    with _FAIL_LOCK:
        stamps = [t for t in _FAIL_ATTEMPTS.get(_fail_key(email), []) if now - t < FAIL_WINDOW_SECONDS]
        _FAIL_ATTEMPTS[_fail_key(email)] = stamps
        return len(stamps) >= FAIL_LIMIT


def _record_password_failure(email: str) -> None:
    with _FAIL_LOCK:
        _FAIL_ATTEMPTS.setdefault(_fail_key(email), []).append(time.monotonic())


def _clear_password_failures(email: str) -> None:
    with _FAIL_LOCK:
        _FAIL_ATTEMPTS.pop(_fail_key(email), None)


def _pick_membership(user, workspace_key: str | None):
    mems = ws.memberships_of(user)
    if not mems:
        abort(403, message="You are not a member of any workspace")
    if not workspace_key:
        return mems[0]
    key = str(workspace_key).strip()
    for m in mems:
        if str(m.workspace_id) == key or m.workspace.slug == key:
            return m
    abort(403, message=f"You are not a member of workspace {key!r}")


def _scopes_for_role(role: str, requested) -> list[str]:
    """Requested scopes, or a sane default, capped by the user's role in that workspace."""
    from platform_app.core.scopes import parse_scope, validate_scopes
    from platform_app.core.workspaces import role_at_least
    if requested:
        scopes = validate_scopes(requested)
    else:
        scopes = ["*:*"] if role_at_least(role, "member") else ["*:read"]
        return validate_scopes(scopes)
    if role_at_least(role, "member"):
        return scopes
    capped = []
    for s in scopes:
        res, act = parse_scope(s)
        capped.append(f"{res}:read" if act in ("write", "*") else s)
    return validate_scopes(capped)


@blp.post("/auth/token")
@blp.arguments(TokenRequestSchema)
@blp.response(201, TokenSchema)
def issue_password_token(data):
    """Exchange email + password for a scoped, workspace-pinned Bearer token with an expiry.

    Default expiry is 30 days. Legacy unscoped `hdb_` tokens (dashboard) still work until
    2026-12-31; this endpoint issues `hdbt_` tokens only. Failed password attempts are
    rate-limited in-process (5 failures per IP+email within 5 minutes).
    """
    from platform_app.core.auth.tokens import TokenError, issue_token as mint_scoped_token

    email = data["email"].lower()
    if _password_rate_limited(email):
        abort(429, message="Too many failed password attempts; try again later")
    user = db.session.execute(db.select(User).filter_by(email=email)).scalar()
    if not user or not user.is_active or not user.check_password(data["password"]):
        _record_password_failure(email)
        abort(401, message="Invalid email or password")
    _clear_password_failures(email)
    membership = _pick_membership(user, data.get("workspace"))
    expires = (data.get("expires") or "30d").strip().lower()
    if expires == "never":
        abort(400, message="Password tokens must expire; use e.g. 30d")
    try:
        scopes = _scopes_for_role(membership.role, data.get("scopes"))
        tok, plaintext = mint_scoped_token(
            scopes=scopes, expires=expires, user=user, workspace=membership.workspace,
            name="password-token", created_by=user)
    except (TokenError, ValueError) as exc:
        db.session.rollback()
        abort(400, message=str(exc))
    db.session.commit()
    log.info("password token issued", extra={"user_id": user.id, "token_id": tok.id,
                                             "workspace_id": membership.workspace_id})
    return {
        "token": plaintext,
        "token_type": "Bearer",
        "workspace": membership.workspace.slug,
        "scopes": list(tok.scopes or []),
        "expires_at": tok.expires_at.isoformat() + "Z" if tok.expires_at else None,
    }


def _token_info(_principal):
    from platform_app.core.auth.tokens import current_token
    tok = current_token()
    if tok is None:
        return None
    return {"id": tok.id, "prefix": tok.prefix, "scopes": list(tok.scopes or []),
            "expires_at": tok.expires_at.isoformat() + "Z" if tok.expires_at else None}


class MeSchema(UserSchema):
    kind = fields.Function(lambda u: "service_account" if getattr(u, "is_service_account", False) else "user")
    token = fields.Function(_token_info, allow_none=True,
                            metadata={"description": "The scoped API token used for this request, if any"})
    workspace = fields.Function(lambda u: getattr(ws.current_workspace(), "slug", None), allow_none=True,
                                metadata={"description": "Current workspace (X-Workspace header, else first)"})
    workspaces = fields.Function(lambda u: WorkspaceMembershipSchema(many=True).dump(ws.memberships_of(u)))


@blp.get("/auth/me")
@blp.doc(security=BEARER)
@blp.response(200, MeSchema)
@login_required
@token_allowed
def me():
    """The currently authenticated user, the current workspace and all of the user's workspaces."""
    return current_user


@blp.get("/users")
@blp.doc(security=BEARER)
@blp.response(200, UserSchema(many=True))
@requires_role("admin")
@requires_scope("users:read")
def list_users():
    """List the members of the current workspace (admin or owner)."""
    return db.session.execute(
        db.select(User).join(Membership, Membership.user_id == User.id)
        .where(Membership.workspace_id == ws.current_workspace_id()).order_by(User.id)).scalars().all()
