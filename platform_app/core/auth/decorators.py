"""Access-control decorators shared by pages and the API.

    @roles_required("owner", "staff")   # page or API view; 401 if anonymous, 403 if wrong role
    @login_required                      # any signed-in user

For HTML pages an anonymous user is redirected to the login page; for /api/* paths a JSON
401/403 is returned instead (see platform_app.core.auth.security.setup_auth).
"""
from functools import wraps

from flask import abort, request
from flask_login import current_user, login_required  # noqa: F401  (re-export)

from platform_app.core.extensions import login_manager


def roles_required(*roles: str):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return login_manager.unauthorized()
            if roles and not current_user.has_role(*roles):
                abort(403, description=f"Requires role: {', '.join(roles)}")
            return fn(*args, **kwargs)
        return wrapper
    return decorator


# Alias: same behaviour, reads nicer on API resources.
api_roles_required = roles_required


def is_api_request() -> bool:
    return request.path.startswith("/api/")
