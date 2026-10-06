"""Shared page UI helpers: form parsing, HTMX responses, role checks for write actions.

Apps and the generators use these so every create/edit/delete form behaves the same way
(CSRF, flash messages, workspace scoping, viewer read-only / member+ write).
"""
from platform_app.core.ui.forms import (  # noqa: F401
    bool_field, flash_error, flash_ok, form_str, htmx_redirect, is_htmx,
    optional_float, optional_int, parse_date, require_write, safe_next,
)
