"""App registry: discovers feature apps under platform_app/apps/<name>/.

Core never imports a specific app. Instead it asks the registry for each app's optional
building blocks, all found by convention:

    apps/<name>/__init__.py   package marker; may define `seed()` and `dashboard_panel(user)`
    apps/<name>/models/       (or models.py)  SQLAlchemy models
    apps/<name>/api/          (or api.py)     modules defining `blp` (flask_smorest.Blueprint)
    apps/<name>/admin/        (or admin.py)   modules defining `register(admin)`
    apps/<name>/views.py      (or views/)     module defining `bp` (flask.Blueprint) for pages
    apps/<name>/jobs.py       (or jobs/)      @job tasks / @nightly_contributor hooks
    apps/<name>/templates/    templates (namespace them: templates/<name>/...)
    apps/<name>/tests/        the app's tests (collected by pytest)
"""
import importlib
import os
import pkgutil
from types import ModuleType

APPS_PACKAGE = "platform_app.apps"
APPS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "apps")


def app_names() -> list[str]:
    """All app packages under platform_app/apps (directories with an __init__.py)."""
    if not os.path.isdir(APPS_DIR):
        return []
    return sorted(
        d for d in os.listdir(APPS_DIR)
        if not d.startswith(("_", ".")) and os.path.isfile(os.path.join(APPS_DIR, d, "__init__.py")))


def app_package(name: str) -> ModuleType:
    return importlib.import_module(f"{APPS_PACKAGE}.{name}")


def app_packages() -> list[ModuleType]:
    return [app_package(n) for n in app_names()]


def app_dir(name: str) -> str:
    return os.path.join(APPS_DIR, name)


def import_submodules(name: str, part: str) -> list[ModuleType]:
    """Import apps/<name>/<part>.py, or every module inside the package apps/<name>/<part>/."""
    base = app_dir(name)
    dotted = f"{APPS_PACKAGE}.{name}.{part}"
    if os.path.isfile(os.path.join(base, part, "__init__.py")):
        pkg = importlib.import_module(dotted)
        mods = [pkg]
        for m in sorted(pkgutil.iter_modules([os.path.join(base, part)]), key=lambda m: m.name):
            if not m.name.startswith("_"):
                mods.append(importlib.import_module(f"{dotted}.{m.name}"))
        return mods
    if os.path.isfile(os.path.join(base, f"{part}.py")):
        return [importlib.import_module(dotted)]
    return []


def collect(part: str, attr: str) -> list:
    """Every `attr` defined by modules in apps/*/<part> (e.g. collect("api", "blp"))."""
    found = []
    for name in app_names():
        for mod in import_submodules(name, part):
            obj = getattr(mod, attr, None)
            if obj is not None and obj not in found:
                found.append(obj)
    return found


def load_models() -> None:
    for name in app_names():
        import_submodules(name, "models")


def template_folders() -> list[str]:
    return [p for p in (os.path.join(app_dir(n), "templates") for n in app_names()) if os.path.isdir(p)]
