"""Who may see Land Intelligence: signed in by session (never a token), current workspace equal
to LAND_WORKSPACE_ID, and a role there listed in LAND_ALLOWED_ROLES (comma list, default
"owner"). With LAND_WORKSPACE_ID empty the app is unconfigured: pages 404, no card."""
from flask import current_app, request

from platform_app.core.config import parse_role_list
from platform_app.core.numbers import parse_int
from platform_app.core.workspaces import safe_current_role, safe_current_workspace_id

DEFAULT_ROLES = "owner"


def parse_roles(raw) -> tuple[str, ...]:
    """'owner, Admin' -> ('owner', 'admin'). Unknown names raise ValueError."""
    return parse_role_list(DEFAULT_ROLES if raw is None else raw, name="LAND_ALLOWED_ROLES")


def allowed_roles() -> tuple[str, ...]:
    try:
        return parse_roles(current_app.config.get("LAND_ALLOWED_ROLES", DEFAULT_ROLES))
    except ValueError:
        return ()  # a bad value set at runtime locks everyone out instead of guessing


def land_workspace_id() -> int | None:
    """LAND_WORKSPACE_ID as an int, or None when unset or not a positive whole number."""
    raw = current_app.config.get("LAND_WORKSPACE_ID")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    try:
        value = parse_int(raw, min=1, field="LAND_WORKSPACE_ID")
    except ValueError:
        return None
    return value


def in_land_workspace() -> bool:
    ws_id = land_workspace_id()
    return ws_id is not None and safe_current_workspace_id() == ws_id


def via_token() -> bool:
    """True when this request was authenticated by a Bearer token (scoped or legacy)."""
    from platform_app.core.auth.tokens import PRINCIPAL_ENV
    return request.environ.get(PRINCIPAL_ENV) is not None


def user_may_view(user) -> bool:
    if not (user and getattr(user, "is_authenticated", False)) or via_token():
        return False
    return in_land_workspace() and safe_current_role() in allowed_roles()
