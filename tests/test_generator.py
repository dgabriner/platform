"""Generator tests: rendering, CLI file output (into a temp repo) and all-or-nothing behavior."""
import ast
import os

import click
import pytest

from platform_app.core.generator import ROOT as ROOT_DIR
from platform_app.core.generator import names, parse_fields, pluralize, render


def test_names_and_plurals():
    assert names("Product")["plural"] == "products"
    assert names("bakery_item")["Class"] == "BakeryItem"
    assert pluralize("category") == "categories" and pluralize("box") == "boxes" and pluralize("day") == "days"
    with pytest.raises(click.BadParameter):
        names("user")
    with pytest.raises(click.BadParameter):
        names("1bad")


def test_parse_fields():
    f = parse_fields("title:str,notes:text?,qty:int,ok:bool")
    assert [x["optional"] for x in f] == [False, True, False, False]
    for bad in ("title", "x:blob", "id:int", ""):
        with pytest.raises(click.BadParameter):
            parse_fields(bad)


def test_render_produces_valid_python():
    files = render(names("widget"), parse_fields("title:str,price:float,due:date?,on:bool"))
    assert set(files) == {"platform_app/apps/demo/models/widget.py", "platform_app/apps/demo/api/widgets.py",
                          "platform_app/apps/demo/admin/widgets.py", "platform_app/apps/demo/tests/test_widgets.py"}
    for src in files.values():
        ast.parse(src)
    assert '__tablename__ = "widgets"' in files["platform_app/apps/demo/models/widget.py"]
    assert 'url_prefix="/api/v1/widgets"' in files["platform_app/apps/demo/api/widgets.py"]


def test_cli_writes_files_and_refuses_overwrite(app, tmp_path, monkeypatch):
    import platform_app.core.generator as gen
    for d in ("platform_app/apps/demo/models", "platform_app/apps/demo/api", "platform_app/apps/demo/admin",
              "platform_app/apps/demo/tests"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "platform_app/apps/demo/__init__.py").write_text("")
    monkeypatch.setattr(gen, "ROOT", str(tmp_path))
    runner = app.test_cli_runner()
    r = runner.invoke(args=["new-feature", "gadget", "--fields", "title:str,qty:int", "--no-migration"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "platform_app/apps/demo/api/gadgets.py").exists() and (tmp_path / "platform_app/apps/demo/tests/test_gadgets.py").exists()
    r = runner.invoke(args=["new-feature", "gadget", "--no-migration"])
    assert r.exit_code != 0 and "Refusing to overwrite" in r.output


def _fake_repo(tmp_path, monkeypatch, apps=("demo",)):
    import platform_app.core.generator as gen
    for a in apps:
        (tmp_path / f"platform_app/apps/{a}").mkdir(parents=True)
        (tmp_path / f"platform_app/apps/{a}/__init__.py").write_text("")
    monkeypatch.setattr(gen, "ROOT", str(tmp_path))


def test_cli_app_option_targets_app_and_creates_packages(app, tmp_path, monkeypatch):
    _fake_repo(tmp_path, monkeypatch, apps=("demo", "pantry"))
    r = app.test_cli_runner().invoke(args=["new-feature", "tmp_flour_bin", "--app", "pantry",
                                           "--fields", "label:str,kg:float", "--no-migration"])
    assert r.exit_code == 0, r.output
    base = tmp_path / "platform_app/apps/pantry"
    for rel in ("models/tmp_flour_bin.py", "api/tmp_flour_bins.py", "admin/tmp_flour_bins.py", "tests/test_tmp_flour_bins.py",
                "models/__init__.py", "api/__init__.py", "admin/__init__.py", "tests/__init__.py"):
        assert (base / rel).exists(), rel
    assert "from platform_app.apps.pantry.models.tmp_flour_bin import TmpFlourBin" in (base / "api/tmp_flour_bins.py").read_text()
    assert not (tmp_path / "platform_app/apps/demo/models").exists()


def test_cli_unknown_app_is_rejected(app, tmp_path, monkeypatch):
    _fake_repo(tmp_path, monkeypatch)
    r = app.test_cli_runner().invoke(args=["new-feature", "gizmo", "--app", "nope", "--no-migration"])
    assert r.exit_code != 0 and "Unknown app 'nope'" in r.output and "demo" in r.output


def test_cli_rejects_existing_table(app, tmp_path, monkeypatch):
    _fake_repo(tmp_path, monkeypatch)
    r = app.test_cli_runner().invoke(args=["new-feature", "product", "--no-migration"])
    assert r.exit_code != 0 and "already exists" in r.output


def test_demo_products_match_generator_output():
    """The committed demo `product` resource is exactly what the generator produces."""
    import os
    from platform_app.core.generator import ROOT
    files = render(names("product"), parse_fields("name:str,description:text?,price:float,in_stock:bool"), "demo")
    for rel, content in files.items():
        with open(os.path.join(ROOT, rel)) as fh:
            assert fh.read() == content, rel


def _snapshot(root):
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        rel = os.path.relpath(dirpath, root)
        out[rel + "/"] = None
        for f in filenames:
            with open(os.path.join(dirpath, f), "rb") as fh:
                out[os.path.join(rel, f)] = fh.read()
    return out


def test_cli_refuses_when_db_not_at_head_and_writes_nothing(app, tmp_path, monkeypatch):
    """The test DB is built with create_all (no alembic_version), i.e. not at head."""
    from platform_app.core.generator import db_revision_status
    _fake_repo(tmp_path, monkeypatch, apps=("demo", "pantry"))
    current, heads = db_revision_status()
    assert current != heads and heads
    before = _snapshot(tmp_path)
    versions_before = sorted(os.listdir(os.path.join(ROOT_DIR, "migrations", "versions")))
    r = app.test_cli_runner().invoke(args=["new-feature", "tmp_jar", "--app", "pantry", "--fields", "label:str"])
    assert r.exit_code != 0
    assert "not at the latest migration" in r.output and "nothing was written" in r.output
    assert _snapshot(tmp_path) == before
    assert sorted(os.listdir(os.path.join(ROOT_DIR, "migrations", "versions"))) == versions_before


def test_cli_rolls_back_every_file_when_a_later_step_fails(app, tmp_path, monkeypatch):
    import flask_migrate

    import platform_app.core.generator as gen
    _fake_repo(tmp_path, monkeypatch, apps=("demo", "pantry"))
    versions = tmp_path / "migrations" / "versions"
    versions.mkdir(parents=True)
    (versions / "0001_initial.py").write_text("# existing\n")
    existing = tmp_path / "platform_app/apps/pantry/api/tmp_jars.py"   # overwritten via --force
    existing.parent.mkdir(parents=True)
    existing.write_text("# hand written\n")
    monkeypatch.setattr(app.extensions["migrate"], "directory", str(tmp_path / "migrations"))
    monkeypatch.setattr(gen, "require_db_at_head", lambda: None)
    monkeypatch.setattr(gen.importlib, "import_module", lambda name: None)

    def failing_migrate(message, rev_id):   # Alembic writes the revision, then fails
        (versions / f"{rev_id}_add_tmp_jars.py").write_text("# half done\n")
        raise SystemExit(1)

    monkeypatch.setattr(flask_migrate, "migrate", failing_migrate)
    before = _snapshot(tmp_path)
    r = app.test_cli_runner().invoke(args=["new-feature", "tmp_jar", "--app", "pantry", "--fields", "label:str",
                                           "--force"])
    assert r.exit_code != 0 and "all generated files were removed" in r.output, r.output
    assert "created  platform_app/apps/pantry/models/tmp_jar.py" in r.output  # it did get that far
    assert _snapshot(tmp_path) == before
    assert existing.read_text() == "# hand written\n"


def test_generated_feature_is_workspace_scoped():
    files = render(names("widget"), parse_fields("title:str,qty:int"), "pantry")
    model = files["platform_app/apps/pantry/models/widget.py"]
    api = files["platform_app/apps/pantry/api/widgets.py"]
    admin = files["platform_app/apps/pantry/admin/widgets.py"]
    tests = files["platform_app/apps/pantry/tests/test_widgets.py"]
    assert "class Widget(WorkspaceScoped, db.Model):" in model
    # every read goes through the current workspace; writes stamp it; roles follow the ladder
    assert "db.select(Widget)" not in api and "db.session.get(" not in api
    assert api.count("Widget.scoped()") == 1 and "Widget.get_scoped_or_404(item_id" in api
    assert "Widget(**data, workspace_id=current_workspace_id())" in api
    assert [line.strip() for line in api.splitlines() if line.startswith("@requires_role")] == [
        '@requires_role("viewer")', '@requires_role("member")', '@requires_role("viewer")',
        '@requires_role("member")', '@requires_role("admin")']
    assert "roles_required" not in api and "login_required" not in api
    assert '"workspace"' in admin and '"workspace_id"' in admin
    assert "def test_workspace_isolation(" in tests and '"X-Workspace": "other-ws"' in tests


def test_generated_feature_declares_token_scopes():
    api = render(names("widget"), parse_fields("title:str"), "pantry")["platform_app/apps/pantry/api/widgets.py"]
    lines = [line.strip() for line in api.splitlines()]
    scopes = [line for line in lines if line.startswith("@requires_scope")]
    assert scopes == ['@requires_scope("widgets:read")', '@requires_scope("widgets:write")',
                      '@requires_scope("widgets:read")', '@requires_scope("widgets:write")',
                      '@requires_scope("widgets:write")']
    # each scope sits right under the role check, so a token gets scopes AND role ceiling
    for i, line in enumerate(lines):
        if line.startswith("@requires_scope"):
            assert lines[i - 1].startswith("@requires_role") and lines[i + 1].startswith("def ")


def test_demo_products_declare_scopes_at_import():
    import platform_app.apps.demo.api.products  # noqa: F401
    from platform_app.core.scopes import KNOWN_SCOPES
    assert {"products:read", "products:write"} <= set(KNOWN_SCOPES)
    assert "platform_app.apps.demo.api.products" in KNOWN_SCOPES["products:write"]
