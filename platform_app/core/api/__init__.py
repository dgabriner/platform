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
