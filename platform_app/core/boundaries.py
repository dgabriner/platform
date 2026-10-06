"""Import boundaries between apps, checked statically (AST, nothing is imported).

Rule: code in platform_app/apps/<x>/ may import platform_app.core.* and its own package, never
another app (platform_app.apps.<y>). Core may not import any app.

Detected forms (in every .py under the app, including tests):
    import platform_app.apps.y[.mod]
    from platform_app.apps.y[.mod] import ...
    from platform_app.apps import y
    from ..y import ...                 (relative import that leaves the app)
    importlib.import_module("platform_app.apps.y...") / __import__("...")   (string literals)

Not detected: dynamic names (import_module(f"...{var}")), attribute access after
`import platform_app` or `from platform_app import apps`, and registry lookups such as
registry.app_package("y"). Keep cross-app access out of apps entirely; share code via core.
"""
import ast
import os
from dataclasses import dataclass

APPS_PACKAGE = "platform_app.apps"


@dataclass(frozen=True)
class Violation:
    path: str        # file path relative to the scanned root
    line: int
    module: str      # the imported module as written / resolved
    target: str      # app that was imported

    def __str__(self):
        return f"{self.path}:{self.line}: imports {self.module} (app {self.target!r})"


def _target_app(module: str) -> str | None:
    if module == APPS_PACKAGE or not module.startswith(APPS_PACKAGE + "."):
        return None
    return module[len(APPS_PACKAGE) + 1:].split(".", 1)[0]


def _resolve_relative(package: str, level: int, module: str | None) -> str:
    parts = package.split(".")
    if level > len(parts):
        return ""
    base = parts[: len(parts) - level + 1]
    return ".".join(base + ([module] if module else []))


def imported_modules(source: str, package: str):
    """Yield (line, module) for every import in `source`; `package` is the module's package
    (used to resolve relative imports). `from pkg import name` also yields pkg.name."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield node.lineno, a.name
        elif isinstance(node, ast.ImportFrom):
            mod = _resolve_relative(package, node.level, node.module) if node.level else (node.module or "")
            if not mod:
                continue
            yield node.lineno, mod
            for a in node.names:
                if a.name != "*":
                    yield node.lineno, f"{mod}.{a.name}"
        elif isinstance(node, ast.Call) and node.args:
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", None)
            arg = node.args[0]
            if name in ("import_module", "__import__") and isinstance(arg, ast.Constant) \
                    and isinstance(arg.value, str):
                yield node.lineno, arg.value


def _iter_py(root: str):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__" and not d.startswith("."))
        for f in sorted(filenames):
            if f.endswith(".py"):
                yield os.path.join(dirpath, f)


def _package_of(path: str, root: str, root_package: str) -> str:
    rel = os.path.relpath(os.path.dirname(path), root)
    parts = [] if rel == "." else rel.split(os.sep)
    return ".".join([root_package] + parts)


def find_violations(apps_dir: str, apps_package: str = APPS_PACKAGE) -> list[Violation]:
    """Cross-app imports in every app under `apps_dir` (the directory of `apps_package`)."""
    out = []
    for name in sorted(os.listdir(apps_dir)):
        app_root = os.path.join(apps_dir, name)
        if name.startswith(("_", ".")) or not os.path.isfile(os.path.join(app_root, "__init__.py")):
            continue
        for path in _iter_py(app_root):
            package = _package_of(path, app_root, f"{apps_package}.{name}")
            with open(path, encoding="utf-8") as fh:
                source = fh.read()
            seen = set()
            for line, module in imported_modules(source, package):
                if apps_package != APPS_PACKAGE and module.startswith(apps_package + "."):
                    module = APPS_PACKAGE + module[len(apps_package):]
                target = _target_app(module)
                if target and target != name and (line, target) not in seen:
                    seen.add((line, target))
                    out.append(Violation(os.path.relpath(path, apps_dir), line, module, target))
    return out


def find_core_violations(core_dir: str, core_package: str = "platform_app.core") -> list[Violation]:
    """Imports of any app from core."""
    out = []
    for path in _iter_py(core_dir):
        package = _package_of(path, core_dir, core_package)
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        seen = set()
        for line, module in imported_modules(source, package):
            target = _target_app(module)
            if target and (line, target) not in seen:
                seen.add((line, target))
                out.append(Violation(os.path.relpath(path, core_dir), line, module, target))
    return out
