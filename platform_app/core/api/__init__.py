"""REST API base (v1). Every module in this package (and in each apps/<name>/api/) that
defines `blp` (a flask_smorest.Blueprint) is registered automatically (the generator relies on this)."""
import importlib
import os
import pkgutil

from flask import Blueprint

from platform_app.core.extensions import api

BEARER = [{"bearerAuth": []}]


def init_api(app):
    api.init_app(app)

    # Serve Swagger UI assets from the swagger-ui-bundle package (no external CDN).
    import swagger_ui_bundle
    assets = Blueprint("swagger_assets", __name__, static_folder=swagger_ui_bundle.swagger_ui_path,
                       static_url_path=app.config["OPENAPI_SWAGGER_UI_URL"].rstrip("/"))
    app.register_blueprint(assets)

    for m in sorted(pkgutil.iter_modules([os.path.dirname(__file__)]), key=lambda m: m.name):
        if m.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{__name__}.{m.name}")
        blp = getattr(mod, "blp", None)
        if blp is not None:
            api.register_blueprint(blp)

    from platform_app.core import registry
    for blp in registry.collect("api", "blp", registry.enabled_names(app)):
        api.register_blueprint(blp)
    _document_auth(app)


def _document_auth(app):
    """bearerAuth + X-Workspace in OpenAPI, listing the token scopes this app declares."""
    from platform_app.core.scopes import enabled_scopes
    with app.app_context():
        scopes = enabled_scopes()
    api.spec.components.security_scheme("bearerAuth", {
        "type": "http", "scheme": "bearer",
        "description": (
            "Scoped API token (`hdbt_...`, from POST /api/v1/auth/token, the dashboard, "
            "`flask tokens create`, or /admin): pinned to one workspace with an expiry (at most "
            "90 days) and scopes, reaches only operations whose `x-required-scopes` it holds, and "
            "never more than its owner's role (a service account's role ceiling). Legacy personal "
            "token (`hdb_...`; deprecated, removal 2026-12-31): acts as the user with no scopes. "
            "Wildcards: `*:read`, `greetings:*`. `series:write` (shared series) is platform-owner "
            "only: only tokens of the owner of the default workspace can hold or use it. Declared scopes: "
            + ", ".join(f"`{s}`" for s in scopes) + "."),
    })
    api.spec.components.parameter("XWorkspace", "header", {
        "name": "X-Workspace", "required": False, "schema": {"type": "string"},
        "description": "Workspace id or slug (default: your first workspace; scoped tokens: their own)."})
