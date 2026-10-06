"""Access-control decorators shared by pages and the API.

    @requires_role("member")   # signed in AND at least `member` in the current workspace
    @login_required            # any signed-in user (no workspace check)

Roles are per workspace and form a ladder (viewer < member < admin < owner), so
@requires_role("member") also admits admins and owners. Anonymous users get 401 (API) or a
redirect to the login page (pages); signed-in users without the role get 403.

    @requires_scope("greetings:write")   # what a scoped API token must carry (no effect otherwise)
    @token_allowed                       # any scoped API token may call this (e.g. /auth/me)

A scoped API token (core.auth.tokens) reaches only endpoints marked with one of the two; its
effective access is its scopes intersected with the role its owner has in its workspace (for a
service account: the role ceiling), so put @requires_role and @requires_scope on the same view.

    @requires_platform_owner   # owner of the default workspace (platform-wide data, e.g. series)

@roles_required(...) is the pre-workspace API, kept as a shim: legacy names map to workspace
roles (owner -> owner, staff -> member, driver -> viewer) and the lowest listed role is required.
"""
from copy import deepcopy
from functools import wraps

from flask import abort, request
from flask_login import current_user, login_required  # noqa: F401  (re-export)

from platform_app.core.extensions import login_manager


def requires_role(minimum: str):
    from platform_app.core.workspaces import normalize_role
    minimum = normalize_role(minimum)  # fail at import time on a typo

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            from platform_app.core.workspaces import current_role, current_workspace_id, role_at_least
            if not current_user.is_authenticated:
                return login_manager.unauthorized()
            if current_workspace_id() is None:
                abort(403, description="You are not a member of any workspace.")
            if not role_at_least(current_role(), minimum):
                abort(403, description=f"Requires the {minimum} role (or higher) in this workspace")
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def requires_platform_owner(fn):
    """Signed in as the platform owner (owner of the default workspace), in any workspace.

    For writes to data shared by every workspace (series). Service accounts are never the
    platform owner, so a bot token gets 403 here whatever its scopes or role ceiling."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        if not getattr(current_user, "is_platform_owner", False):
            abort(403, description="Series are shared by every workspace; only the platform owner "
                                   "(owner of the default workspace) may change them")
        return fn(*args, **kwargs)
    return wrapper


def roles_required(*roles: str):
    """Compatibility shim for requires_role (see module docstring)."""
    from platform_app.core.workspaces import RANK, normalize_role
    if not roles:
        return requires_role("viewer")
    return requires_role(min((normalize_role(r) for r in roles), key=RANK.__getitem__))


def requires_scope(scope: str):
    """Require `scope` when the request is authenticated by a scoped API token. Declares the
    scope (core.scopes.KNOWN_SCOPES) and documents it in OpenAPI as x-required-scopes."""
    from platform_app.core.scopes import declare_scope, parse_scope
    resource, action = parse_scope(scope)  # fail at import time on a typo
    if "*" in (resource, action):
        raise ValueError(f"Endpoints must declare a concrete scope, not {scope!r}")

    def decorator(fn):
        declare_scope(scope, fn.__module__)

        @wraps(fn)
        def wrapper(*args, **kwargs):
            from platform_app.core.auth.tokens import current_token
            tok = current_token()
            if tok is not None and not tok.allows(scope):
                abort(403, description=f"This token lacks the {scope} scope")
            return fn(*args, **kwargs)
        wrapper._token_scopes = tuple(getattr(fn, "_token_scopes", ())) + (scope,)
        apidoc = deepcopy(getattr(fn, "_apidoc", {}))
        manual = apidoc.setdefault("manual_doc", {})
        manual["x-required-scopes"] = sorted(set(manual.get("x-required-scopes", [])) | {scope})
        wrapper._apidoc = apidoc
        return wrapper
    return decorator


def token_allowed(fn):
    """Let any valid scoped API token call this endpoint (no particular scope needed)."""
    fn._token_allowed = True
    return fn


def current_user_id():
    """id of the signed-in *human* user, or None (anonymous or a service account)."""
    if current_user.is_authenticated and not getattr(current_user, "is_service_account", False):
        return current_user.id
    return None


# Alias: same behaviour, reads nicer on API resources.
api_roles_required = roles_required


def is_api_request() -> bool:
    return request.path.startswith("/api/")
