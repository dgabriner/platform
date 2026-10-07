"""Connector registry. Core connectors live in core/connectors/; an app adds its own in
apps/<name>/connectors.py (or a connectors/ package) with @register, loaded when the app is
enabled. Connectors of disabled apps are hidden, like their jobs."""
from platform_app.core.connectors.base import Connector

CONNECTORS: dict[str, type] = {}   # process-global, like jobs.TASKS
FRAMEWORK_MODULES = {"archive", "base", "budget", "cache", "http", "ratelimit", "registry", "testing", "xlsx_lite"}  # every other module is a connector


def register(cls):
    if not (isinstance(cls, type) and issubclass(cls, Connector)) or not cls.name:
        raise TypeError("@register needs a Connector subclass with a name")
    existing = CONNECTORS.get(cls.name)
    if existing is not None and existing is not cls and \
            (existing.__module__, existing.__qualname__) != (cls.__module__, cls.__qualname__):
        raise ValueError(f"Connector name {cls.name!r} is already used by {existing.__module__}")
    CONNECTORS[cls.name] = cls
    return cls


def enabled_connectors() -> dict[str, type]:
    from platform_app.core.registry import owned_by_enabled_app
    return {n: c for n, c in sorted(CONNECTORS.items()) if owned_by_enabled_app(c)}


def get_connector(name: str, config: dict | None = None) -> Connector:
    """An instance configured from `config` (default: current_app.config)."""
    cls = enabled_connectors().get(name)
    if cls is None:
        raise KeyError(f"Unknown connector {name!r} (or its app is disabled); "
                       f"available: {', '.join(enabled_connectors()) or 'none'}")
    if config is None:
        from flask import current_app
        config = current_app.config
    return cls(config)


def load_connectors(app) -> None:
    """Import core connectors and those of enabled apps (called from create_app)."""
    import importlib
    import os
    import pkgutil

    from platform_app.core import registry
    here = os.path.dirname(__file__)
    for m in sorted(pkgutil.iter_modules([here]), key=lambda m: m.name):
        if not m.name.startswith("_") and m.name not in FRAMEWORK_MODULES:
            importlib.import_module(f"platform_app.core.connectors.{m.name}")  # core connectors
    for name in registry.enabled_names(app):
        registry.import_submodules(name, "connectors")
