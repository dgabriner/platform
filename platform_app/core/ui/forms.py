"""Small helpers for HTML form views (HTMX and full-page)."""
from datetime import date
from urllib.parse import urlparse

from flask import flash, redirect, request
from flask_login import current_user

from platform_app.core.numbers import parse_finite
from platform_app.core.workspaces import current_role, role_at_least


def is_htmx() -> bool:
    return request.headers.get("HX-Request", "").lower() == "true"


def require_write():
    """True when the current user may create/edit/delete rows (member and above)."""
    return current_user.is_authenticated and role_at_least(current_role(), "member")


def flash_ok(message: str):
    flash(message, "success")


def flash_error(message: str):
    flash(message, "error")


def form_str(name: str, *, required: bool = False, max_len: int = 200) -> str | None:
    raw = (request.form.get(name) or "").strip()
    if not raw:
        if required:
            raise ValueError(f"{name} is required")
        return None
    return raw[:max_len]


def bool_field(name: str, default: bool = False) -> bool:
    raw = request.form.get(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on", "y"}


def optional_int(name: str) -> int | None:
    raw = (request.form.get(name) or "").strip()
    if not raw:
        return None
    return int(raw)


def optional_float(name: str) -> float | None:
    """Blank is None. Otherwise a finite float; nan, inf and 1e400 raise NotFiniteError (a ValueError)."""
    raw = (request.form.get(name) or "").strip()
    if not raw:
        return None
    return parse_finite(raw, field=name)


def parse_date(name: str, *, required: bool = False) -> date | None:
    raw = (request.form.get(name) or "").strip()
    if not raw:
        if required:
            raise ValueError(f"{name} is required")
        return None
    return date.fromisoformat(raw)


def htmx_redirect(url: str):
    """Full redirect for HTMX (HX-Redirect) or a normal 302 for classic forms."""
    if is_htmx():
        from flask import make_response
        resp = make_response("", 204)
        resp.headers["HX-Redirect"] = url
        return resp
    return redirect(url)


def safe_next(default: str) -> str:
    """Prefer a same-origin next= query/form value; otherwise default."""
    nxt = (request.values.get("next") or "").strip()
    if not nxt:
        return default
    parsed = urlparse(nxt)
    if parsed.scheme or parsed.netloc:
        return default
    return nxt
