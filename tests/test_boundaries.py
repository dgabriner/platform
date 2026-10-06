"""Apps never import each other (and core never imports an app): static AST check."""
import os
import textwrap

import platform_app.apps
import platform_app.core
from platform_app.core.boundaries import find_core_violations, find_violations

APPS_DIR = os.path.dirname(platform_app.apps.__file__)
CORE_DIR = os.path.dirname(platform_app.core.__file__)


def test_real_apps_respect_boundaries():
    assert [str(v) for v in find_violations(APPS_DIR)] == []


def test_core_never_imports_an_app():
    assert [str(v) for v in find_core_violations(CORE_DIR)] == []


def _write(base, rel, src):
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(src).lstrip())


def test_cross_app_imports_are_flagged(tmp_path):
    for app in ("alpha", "beta"):
        _write(tmp_path, f"{app}/__init__.py", "")
    _write(tmp_path, "alpha/models/__init__.py", "")
    _write(tmp_path, "alpha/views.py", """
        import platform_app.apps.beta.models
        from platform_app.apps.beta.models import Thing
        from platform_app.apps import beta
        from platform_app.apps import alpha
        from platform_app.core.extensions import db
        from .models import Mine
    """)
    _write(tmp_path, "alpha/models/stuff.py", """
        import importlib

        from ...beta import helpers
        from .. import views
        mod = importlib.import_module("platform_app.apps.beta.jobs")
        same = importlib.import_module("platform_app.apps.alpha.views")
    """)
    _write(tmp_path, "alpha/tests/test_x.py", "from platform_app.apps.beta import seed\n")
    _write(tmp_path, "beta/models.py", """
        from platform_app.apps.beta import helpers
        from platform_app.core.models import User
        from . import helpers as h
    """)
    _write(tmp_path, "_skeleton/__init__.py", "import platform_app.apps.beta\n")  # not an app

    found = sorted((v.path, v.line, v.target) for v in find_violations(str(tmp_path)))
    assert found == [
        ("alpha/models/stuff.py", 3, "beta"),
        ("alpha/models/stuff.py", 5, "beta"),
        ("alpha/tests/test_x.py", 1, "beta"),
        ("alpha/views.py", 1, "beta"),
        ("alpha/views.py", 2, "beta"),
        ("alpha/views.py", 3, "beta"),
    ]
    assert all(v.target == "beta" for v in find_violations(str(tmp_path)))
    assert "imports platform_app.apps.beta.jobs (app 'beta')" in "\n".join(map(str, find_violations(str(tmp_path))))


def test_core_import_of_app_is_flagged(tmp_path):
    _write(tmp_path, "registry.py", "from platform_app.apps.demo import seed\n")
    _write(tmp_path, "ok.py", "from platform_app.core import registry\nimport platform_app.apps\n")
    assert [(v.path, v.target) for v in find_core_violations(str(tmp_path))] == [("registry.py", "demo")]
