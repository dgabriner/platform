"""App discovery (core.registry) and the core -> apps dependency direction."""
import ast
import pathlib

from platform_app.core import registry

CORE = pathlib.Path(registry.__file__).parent


def test_demo_app_discovered():
    assert "demo" in registry.app_names()
    mods = {m.__name__ for m in registry.import_submodules("demo", "api")}
    assert {"platform_app.apps.demo.api.greetings", "platform_app.apps.demo.api.products"} <= mods
    assert registry.import_submodules("demo", "does_not_exist") == []
    assert any(p.endswith("apps/demo/templates") for p in registry.template_folders())


def test_app_parts_registered(app, client):
    names = {bp.name for bp in registry.collect("api", "blp")}
    assert {"greetings_api", "products_api"} <= names
    assert "demo" in app.blueprints
    from platform_app.core.extensions import db
    assert {"greetings", "products"} <= set(db.metadata.tables)


def test_core_never_imports_an_app():
    offenders = []
    for path in CORE.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            mods = []
            if isinstance(node, ast.ImportFrom) and node.module:
                mods = [node.module]
            elif isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            offenders += [f"{path.relative_to(CORE)}: {m}" for m in mods if m.startswith("platform_app.apps")]
    assert offenders == []
