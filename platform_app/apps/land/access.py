"""Who may see Land Intelligence: signed in by session (never a token) with a workspace role
listed in LAND_ALLOWED_ROLES (comma list, default "owner")."""
from flask import current_app, request

from platform_app.core.config import parse_role_list
from platform_app.core.workspaces import safe_current_role

DEFAULT_ROLES = "owner"


def parse_roles(raw) -> tuple[str, ...]:
    """'owner, Admin' -> ('owner', 'admin'). Unknown names raise ValueError."""
    return parse_role_list(DEFAULT_ROLES if raw is None else raw, name="LAND_ALLOWED_ROLES")


def allowed_roles() -> tuple[str, ...]:
    try:
        return parse_roles(current_app.config.get("LAND_ALLOWED_ROLES", DEFAULT_ROLES))
    except ValueError:
        return ()  # a bad value set at runtime locks everyone out instead of guessing


def via_token() -> bool:
    """True when this request was authenticated by a Bearer token (scoped or legacy)."""
    from platform_app.core.auth.tokens import PRINCIPAL_ENV
    return request.environ.get(PRINCIPAL_ENV) is not None


def user_may_view(user) -> bool:
    if not (user and getattr(user, "is_authenticated", False)) or via_token():
        return False
    return safe_current_role() in allowed_roles()
