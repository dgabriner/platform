"""Model package. Every module in this package is imported automatically so that
Alembic autogenerate and the app see all models (the feature generator relies on this)."""
import importlib
import pkgutil

from app.extensions import db  # noqa: F401

for _m in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
    if not _m.name.startswith("_"):
        importlib.import_module(f"{__name__}.{_m.name}")

from app.models.greeting import Greeting  # noqa: E402,F401
from app.models.counter import Counter  # noqa: E402,F401
from app.models.user import User, ROLES  # noqa: E402,F401
from app.models.job import Job, JOB_STATUSES  # noqa: E402,F401
