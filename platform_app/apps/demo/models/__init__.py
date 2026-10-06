"""Demo models. Every module here is imported automatically (the generator relies on this)."""
import importlib
import pkgutil

for _m in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
    if not _m.name.startswith("_"):
        importlib.import_module(f"{__name__}.{_m.name}")

from platform_app.apps.demo.models.greeting import Greeting  # noqa: E402,F401
from platform_app.apps.demo.models.product import Product  # noqa: E402,F401
