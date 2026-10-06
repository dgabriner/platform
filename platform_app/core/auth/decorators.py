"""Access-control decorators shared by pages and the API.

    @requires_role("member")   # signed in AND at least `member` in the current workspace
    @login_required            # any signed-in user (no workspace check)

Roles are per workspace and form a ladder (viewer < member < admin < owner), so
@requires_role("member") also admits admins and owners. Anonymous users get 401 (API) or a
redirect to the login page (pages); signed-in users without the role get 403.

@roles_required(...) is the pre-workspace API, kept as a shim: legacy names map to workspace
roles (owner -> owner, staff -> member, driver -> viewer) and the lowest listed role is required.
"""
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


def roles_required(*roles: str):
    """Compatibility shim for requires_role (see module docstring)."""
    from platform_app.core.workspaces import RANK, normalize_role
    if not roles:
        return requires_role("viewer")
    return requires_role(min((normalize_role(r) for r in roles), key=RANK.__getitem__))


# Alias: same behaviour, reads nicer on API resources.
api_roles_required = roles_required


def is_api_request() -> bool:
    return request.path.startswith("/api/")
