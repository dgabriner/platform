"""App registry: discovers feature apps under platform_app/apps/<name>/ and decides which are
enabled (ENABLED_APPS). Core never imports a specific app; it asks the registry.

Conventions inside apps/<name>/ (all optional):

    __init__.py   APP = AppManifest(...) (name, title, nav items, home endpoint);
                  hooks: seed(), dashboard_panel(user)
    models/       (or models.py)  SQLAlchemy models, loaded for EVERY discovered app, enabled or
                  not, so Alembic sees one consistent schema (tables of disabled apps remain)
    api/          (or api.py)     modules defining `blp` (flask_smorest.Blueprint)
    admin/        (or admin.py)   modules defining `register(admin)`
    views.py      (or views/)     module defining `bp` (flask.Blueprint) for pages
    ui/          modules defining `bp` for generated create/edit/delete page forms
    jobs.py       (or jobs/)      @job tasks / @nightly_contributor hooks
    connectors.py (or connectors/) data connectors (@register from core.connectors)
    search.py     SOURCES = [core.search.SearchSource(...)]: main table rows for /search
    templates/    templates (namespace them: templates/<name>/...)
    tests/        the app's tests (collected by pytest)

Every helper taking `names` defaults to *all discovered* apps; core passes the enabled list
(see enabled_names()).
"""
import importlib
import os
import pkgutil
from types import ModuleType

from platform_app.core.manifest import AppManifest

APPS_PACKAGE = "platform_app.apps"


# --- discovery -------------------------------------------------------------------------
def apps_dirs() -> list[str]:
    """Directories searched for apps: the platform_app.apps package path (extensible)."""
    return list(importlib.import_module(APPS_PACKAGE).__path__)


def app_dir(name: str) -> str:
    for base in apps_dirs():
        if os.path.isfile(os.path.join(base, name, "__init__.py")):
            return os.path.join(base, name)
    return os.path.join(apps_dirs()[0], name)


def app_names() -> list[str]:
    """All discovered app packages (directories with an __init__.py), sorted by name."""
    found = set()
    for base in apps_dirs():
        if os.path.isdir(base):
            found.update(d for d in os.listdir(base)
                         if not d.startswith(("_", ".")) and os.path.isfile(os.path.join(base, d, "__init__.py")))
    return sorted(found)


def app_package(name: str) -> ModuleType:
    return importlib.import_module(f"{APPS_PACKAGE}.{name}")


def app_packages(names=None) -> list[ModuleType]:
    return [app_package(n) for n in (app_names() if names is None else names)]


def manifest(name: str) -> AppManifest:
    m = getattr(app_package(name), "APP", None)
    if m is None:
        return AppManifest(name=name)
    if not isinstance(m, AppManifest):
        raise TypeError(f"apps/{name}: APP must be an AppManifest, got {type(m).__name__}")
    if m.name != name:
        raise ValueError(f"apps/{name}: manifest name {m.name!r} must match the package name")
    return m


def manifests(names=None) -> list[AppManifest]:
    ms = [manifest(n) for n in (app_names() if names is None else names)]
    return sorted(ms, key=lambda m: (m.order, m.name))


# --- enabling --------------------------------------------------------------------------
def parse_enabled(value) -> list[str] | None:
    """ENABLED_APPS value -> list of names, or None meaning "all discovered".

    Accepts None / "" / "all" / "*" (all), "none" (no apps), "a,b" or a list/tuple.
    """
    if value is None:
        return None
    if isinstance(value, str):
        v = value.strip()
        if v.lower() in ("", "all", "*"):
            return None
        if v.lower() == "none":
            return []
        value = v.split(",")
    names = []
    for n in value:
        n = str(n).strip()
        if n and n not in names:
            names.append(n)
    return names


def resolve_enabled(value) -> list[str]:
    """Validate ENABLED_APPS against discovered apps; returns enabled names (manifest order)."""
    discovered = app_names()
    wanted = parse_enabled(value)
    if wanted is None:
        wanted = discovered
    unknown = [n for n in wanted if n not in discovered]
    if unknown:
        raise RuntimeError(f"ENABLED_APPS lists unknown app(s) {unknown}; discovered: {discovered}")
    return [m.name for m in manifests(wanted)]


def enabled_names(app=None) -> list[str]:
    """Enabled app names for `app` (default current_app). Outside an app context: all apps."""
    if app is None:
        from flask import current_app, has_app_context
        if not has_app_context():
            return app_names()
        app = current_app
    state = app.extensions.get("platform_apps")
    return list(state["enabled"]) if state else app_names()


def is_enabled(name: str, app=None) -> bool:
    return name in enabled_names(app)


def owner_app(module_name: str) -> str | None:
    """App that owns a dotted module name (platform_app.apps.<x>...), or None for core."""
    prefix = APPS_PACKAGE + "."
    if module_name and module_name.startswith(prefix):
        return module_name[len(prefix):].split(".", 1)[0]
    return None


def owned_by_enabled_app(obj, app=None) -> bool:
    """True for core objects and objects defined in an enabled app."""
    owner = owner_app(getattr(obj, "__module__", "") or "")
    return owner is None or is_enabled(owner, app)


# --- module loading --------------------------------------------------------------------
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


def collect(part: str, attr: str, names=None) -> list:
    """Every `attr` defined by modules in apps/<name>/<part> (e.g. collect("api", "blp"))."""
    found = []
    for name in (app_names() if names is None else names):
        for mod in import_submodules(name, part):
            obj = getattr(mod, attr, None)
            if obj is not None and obj not in found:
                found.append(obj)
    return found


def load_models() -> None:
    """Import models of ALL discovered apps (enabled or not): one schema for Alembic."""
    for name in app_names():
        import_submodules(name, "models")


def template_folders(names=None) -> list[str]:
    folders = (os.path.join(app_dir(n), "templates") for n in (app_names() if names is None else names))
    return [p for p in folders if os.path.isdir(p)]


# --- per-request helpers used by templates ---------------------------------------------
def nav_items(user=None, app=None) -> list[dict]:
    """Visible nav entries of enabled apps: [{"app", "label", "url", "endpoint"}]."""
    from flask import url_for
    from werkzeug.routing import BuildError

    items = []
    for m in manifests(enabled_names(app)):
        for item in m.nav:
            if not item.visible_to(user):
                continue
            try:
                url = url_for(item.endpoint)
            except BuildError:
                continue
            items.append({"app": m.name, "label": item.label, "url": url, "endpoint": item.endpoint})
    return items


def site_root_endpoint(app) -> str | None:
    """home_endpoint of the first enabled manifest (by order) that sets site_root=True, or None."""
    for m in manifests(enabled_names(app)):
        if m.site_root and m.home_endpoint:
            return m.home_endpoint
    return None


def home_endpoint(app) -> str | None:
    """HOME_ENDPOINT config if set, else the first enabled app manifest's home_endpoint."""
    explicit = app.config.get("HOME_ENDPOINT")
    if explicit:
        return explicit
    for m in manifests(enabled_names(app)):
        if m.home_endpoint:
            return m.home_endpoint
    return None
