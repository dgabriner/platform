"""Who may open Ashtanga pages.

Two kinds of data, two rules:

* Reference content (series, sequences, the asana library, illustrations) is the same for
  everybody. By default any signed-in user may read it. `ASHTANGA_PUBLIC=1` opens it to anonymous
  readers too. The content is still draft, so the pages say so and carry `noindex`. Turning it on
  is a deploy setting, which is T3 and stays Danny's call.
* Private practice data (journal, custom sequences, progress; not built yet) will be
  workspace scoped rows owned by one user. It must never use `reference_access`: it needs a
  signed-in user and a current workspace, through `private_access` below.

Nothing here reads the workspace for reference pages: the library does not belong to a workspace.
"""
from functools import wraps

from flask import abort, current_app
from flask_login import current_user

from platform_app.core.extensions import login_manager
from platform_app.core.workspaces import safe_current_workspace_id


def public_reference() -> bool:
    return bool(current_app.config.get("ASHTANGA_PUBLIC"))


def signed_in() -> bool:
    return bool(current_user and current_user.is_authenticated and getattr(current_user, "is_active", True))


def may_read_reference(user=None) -> bool:
    if public_reference():
        return True
    user = current_user if user is None else user
    return bool(user and getattr(user, "is_authenticated", False) and getattr(user, "is_active", True))


def reference_access(fn):
    """Reference pages: anyone when ASHTANGA_PUBLIC is on, else a signed-in user (anonymous
    visitors go to sign in and come back)."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not may_read_reference():
            return login_manager.unauthorized()
        return fn(*args, **kwargs)
    return wrapper


def private_access(fn):
    """For future private practice data: a signed-in user with a current workspace, always, whatever
    ASHTANGA_PUBLIC says. Rows behind it must be filtered by workspace and by user."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not signed_in():
            return login_manager.unauthorized()
        if safe_current_workspace_id() is None:
            abort(403, description="Join or pick a workspace first.")
        return fn(*args, **kwargs)
    return wrapper
