"""API token scopes: "<resource>:<action>", e.g. "greetings:read" or "products:write".

Endpoints declare the scope they need with @requires_scope (core.auth.decorators); declaring is
also how a scope becomes known (KNOWN_SCOPES), so generated features register theirs on import.

A granted scope matches a required one when it is equal, or uses a wildcard on one side:
"*:read" (read on every resource), "greetings:*" (every action on greetings), "*:*".
Actions do not imply each other: "write" does not include "read".

PLATFORM_OWNER_SCOPES are writes to platform-wide data (today: series:write). Only tokens owned
by the platform owner (a user who owns the default workspace) carry them: issuing one explicitly
to anyone else fails, and a wildcard such as "*:*" or "*:write" never grants them to anyone else.
"""
import re

SCOPE_RE = re.compile(r"^(\*|[a-z][a-z0-9_-]*):(\*|[a-z][a-z0-9_]*)$")
KNOWN_SCOPES: dict[str, set] = {}   # scope -> modules declaring it (process-global, like TASKS)
PLATFORM_OWNER_SCOPES = frozenset({"series:write"})   # shared, cross-workspace data writes


def parse_scope(scope: str) -> tuple[str, str]:
    scope = (scope or "").strip()
    if not SCOPE_RE.match(scope):
        raise ValueError(f"Invalid scope {scope!r}; use resource:action, e.g. greetings:read or *:read")
    resource, action = scope.split(":")
    return resource, action


def declare_scope(scope: str, module: str = "") -> str:
    resource, action = parse_scope(scope)
    if "*" in (resource, action):
        raise ValueError(f"Endpoints must declare a concrete scope, not {scope!r}")
    KNOWN_SCOPES.setdefault(scope, set()).add(module)
    return scope


def enabled_scopes() -> list[str]:
    """Declared scopes of core and of apps enabled for the current Flask app."""
    from platform_app.core.registry import is_enabled, owner_app

    def ok(module):
        owner = owner_app(module)
        return owner is None or is_enabled(owner)
    return sorted(s for s, mods in KNOWN_SCOPES.items() if any(ok(m) for m in mods))


def scope_matches(granted: str, required: str) -> bool:
    try:
        g_res, g_act = parse_scope(granted)
        r_res, r_act = parse_scope(required)
    except ValueError:
        return False
    return g_res in ("*", r_res) and g_act in ("*", r_act)


def validate_scopes(scopes) -> list[str]:
    """Normalize scopes for a new token; each must match at least one declared scope."""
    known = enabled_scopes()
    out = []
    for s in scopes:
        s = s.strip()
        if not s:
            continue
        parse_scope(s)
        if not any(scope_matches(s, k) for k in known):
            raise ValueError(f"Scope {s!r} matches no declared scope; known: {', '.join(known)}")
        if s not in out:
            out.append(s)
    if not out:
        raise ValueError("At least one scope is required")
    return sorted(out)


def platform_owner_scopes_in(scopes) -> list[str]:
    """Granted scopes that explicitly name a platform-owner scope ("series:write" or
    "series:*"). Resource wildcards ("*:write", "*:*") are not listed: they stay allowed for
    other scopes but never grant a platform-owner scope to a non-owner (see ApiToken.allows)."""
    out = []
    for s in scopes:
        try:
            res, _act = parse_scope(s)
        except ValueError:
            continue
        if res != "*" and any(scope_matches(s, o) for o in PLATFORM_OWNER_SCOPES):
            out.append(s)
    return out
