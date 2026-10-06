"""Bearer authentication for scoped API tokens (and legacy user tokens).

Runs before every request that carries `Authorization: Bearer ...`:

* `hdbt_...` scoped token (core.models.ApiToken): must be active (not revoked, not expired,
  owner enabled), else 401. Its owner (user or service account) becomes current_user for this
  request, the request is pinned to the token's workspace, and it may only reach endpoints that
  declare a scope (@requires_scope) or are explicitly marked @token_allowed; others answer 403.
* `hdb_...` legacy personal token (users.api_token_hash): still accepted until LEGACY_TOKEN_REMOVAL
  (2026-12-31); each use logs a deprecation warning. Prefer scoped `hdbt_` tokens from the
  dashboard, POST /api/v1/auth/token, `flask tokens create`, or /admin.
* Anything else presented as a Bearer token: 401 (no silent fallback to anonymous).

The plaintext token is never logged; log lines carry token_id / prefix only.
"""
import logging
from datetime import timedelta

from flask import current_app, jsonify, request
from sqlalchemy import update

from platform_app.core.extensions import db, login_manager
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.auth.tokens")
LEGACY_TOKEN_REMOVAL = "2026-12-31"  # last day legacy hdb_ personal tokens are supported
TOKEN_ENV = "platform_app.api_token"
PRINCIPAL_ENV = "platform_app.bearer_principal"
TOUCH_EVERY = timedelta(seconds=60)   # last_used_at is written at most once a minute per token
MAX_TOKEN_AGE = timedelta(days=90)    # hard cap for every token expiry (CLI, /auth/token, admin, service)


def bearer_token() -> str | None:
    auth = request.headers.get("Authorization", "")
    return auth[7:].strip() if auth.lower().startswith("bearer ") else None


def current_token():
    """The ApiToken authenticating this request, or None (session or legacy token or anonymous)."""
    from flask import has_request_context
    return request.environ.get(TOKEN_ENV) if has_request_context() else None


def _unauthorized(message):
    resp = jsonify(code=401, status="Unauthorized", message=message)
    resp.status_code = 401
    resp.headers["WWW-Authenticate"] = 'Bearer error="invalid_token"'
    return resp


def _touch(tok):
    now = utcnow()
    if tok.last_used_at is None or now - tok.last_used_at >= TOUCH_EVERY:
        db.session.execute(update(type(tok)).where(type(tok).id == tok.id).values(last_used_at=now))
        db.session.commit()
        tok.last_used_at = now


def authenticate_bearer():
    raw = bearer_token()
    if raw is None:
        return None
    from platform_app.core.models import ApiToken, User
    tok = ApiToken.find(raw)
    if tok is not None:
        problem = tok.problem()
        if problem:
            log.info("api token rejected", extra={"token_id": tok.id, "token_prefix": tok.prefix, "reason": problem})
            return _unauthorized(f"Token {problem}")
        request.environ[TOKEN_ENV] = tok
        request.environ[PRINCIPAL_ENV] = tok.principal
        login_manager._update_request_context_with_user(tok.principal)  # the token wins over a session
        _touch(tok)
        return None
    user = User.from_api_token(raw)
    if user is not None and user.is_active:
        log.warning(
            "deprecated legacy hdb_ token used; remove by %s",
            LEGACY_TOKEN_REMOVAL,
            extra={"user_id": user.id, "removal_date": LEGACY_TOKEN_REMOVAL},
        )
        request.environ[PRINCIPAL_ENV] = user
        return None
    return _unauthorized("Invalid or expired token")


def enforce_token_endpoints():
    """Default deny: a scoped token only reaches endpoints that declare what it needs."""
    if current_token() is None or request.endpoint is None:
        return None
    view = current_app.view_functions.get(request.endpoint)
    if view is None or getattr(view, "_token_scopes", None) or getattr(view, "_token_allowed", False):
        return None
    resp = jsonify(code=403, status="Forbidden", message="This endpoint is not available to API tokens")
    resp.status_code = 403
    return resp


def init_tokens(app):
    app.before_request(authenticate_bearer)
    app.before_request(enforce_token_endpoints)


# --- issuing (shared by `flask tokens` and the admin view) --------------------------------
class TokenError(ValueError):
    pass


def parse_expires(value: str | None, now=None, *, allow_never: bool = False):
    """'90d' / '12h' / '30m' / 'YYYY-MM-DD' -> naive UTC datetime at most 90 days out.

    'never' returns None only when allow_never is True (service-account tokens via CLI/admin).
    Password tokens (/auth/token) and user tokens always refuse 'never' and any expiry past 90 days.
    """
    import re
    from datetime import datetime
    now = now or utcnow()
    v = (value or "").strip().lower()
    if v == "never":
        if not allow_never:
            raise TokenError(
                "Expiry is required (at most 90 days); 'never' is only allowed for "
                "service-account tokens")
        return None
    m = re.fullmatch(r"(\d+)\s*([dhm])", v)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        if n <= 0:
            raise TokenError("Expiry must be in the future")
        when = now + {"d": timedelta(days=n), "h": timedelta(hours=n), "m": timedelta(minutes=n)}[unit]
    else:
        try:
            when = datetime.fromisoformat(v)
        except ValueError:
            raise TokenError(
                f"Cannot read expiry {value!r}; use 90d, 12h, 30m, YYYY-MM-DD"
                + (" or never" if allow_never else "")) from None
        if when <= now:
            raise TokenError("Expiry must be in the future")
    if when > now + MAX_TOKEN_AGE:
        raise TokenError("Token expiry is at most 90 days")
    return when


def create_service_account(name: str, workspace, role_ceiling: str = "viewer", created_by=None):
    from platform_app.core.models import ServiceAccount
    from platform_app.core.models.api_token import SERVICE_ACCOUNT_CEILINGS
    name = (name or "").strip()
    if not name or len(name) > 80:
        raise TokenError("Service account name is required (at most 80 characters)")
    if role_ceiling not in SERVICE_ACCOUNT_CEILINGS:
        raise TokenError(f"Role ceiling must be one of {', '.join(SERVICE_ACCOUNT_CEILINGS)}")
    if db.session.execute(db.select(ServiceAccount).filter_by(workspace_id=workspace.id, name=name)).scalar():
        raise TokenError(f"Service account {name!r} already exists in {workspace.slug!r}")
    sa = ServiceAccount(name=name, workspace=workspace, role_ceiling=role_ceiling, created_by=created_by)
    db.session.add(sa)
    return sa


def issue_token(*, scopes, expires="90d", service_account=None, user=None, workspace=None, name="",
                created_by=None):
    """Validate and create a scoped token. Returns (ApiToken, plaintext); the caller shows the
    plaintext once and commits. Nothing here logs the plaintext."""
    from platform_app.core.models import ApiToken
    from platform_app.core.scopes import validate_scopes
    from platform_app.core.workspaces import membership
    if (service_account is None) == (user is None):
        raise TokenError("A token belongs to exactly one service account or user")
    try:
        scopes = validate_scopes(scopes)
    except ValueError as exc:
        raise TokenError(str(exc)) from None
    from platform_app.core.scopes import platform_owner_scopes_in
    owner_only = platform_owner_scopes_in(scopes)
    if owner_only and (service_account is not None or user is None or not user.is_platform_owner):
        raise TokenError(
            f"{', '.join(owner_only)}: writes to shared series are limited to tokens of the platform "
            "owner (owner of the default workspace); service accounts cannot hold it")
    # 'never' only for service-account tokens; user / password tokens must expire within 90 days.
    expires_at = parse_expires(expires, allow_never=service_account is not None)
    if service_account is not None:
        if service_account.disabled:
            raise TokenError("Service account is disabled")
        if workspace is not None and workspace.id != service_account.workspace_id:
            raise TokenError("A service account's tokens are pinned to its own workspace")
        workspace = service_account.workspace
    else:
        if workspace is None or membership(user, workspace) is None:
            raise TokenError("User tokens are pinned to a workspace the user belongs to")
    tok, plaintext = ApiToken.issue(workspace=workspace, scopes=scopes, user=user,
                                    service_account=service_account, expires_at=expires_at, name=name,
                                    created_by=created_by)
    db.session.flush()
    log.info("api token created", extra={"token_id": tok.id, "token_prefix": tok.prefix,
                                         "workspace_id": workspace.id, "scopes": scopes})
    return tok, plaintext


def revoke_token(tok):
    if tok.revoked_at is None:
        tok.revoked_at = utcnow()
        log.info("api token revoked", extra={"token_id": tok.id, "token_prefix": tok.prefix})
    return tok
