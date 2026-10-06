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
                          "platform_app/apps/demo/admin/widgets.py", "platform_app/apps/demo/ui/widgets.py",
                          "platform_app/apps/demo/templates/demo/widgets_list.html",
                          "platform_app/apps/demo/templates/demo/widgets_edit.html",
                          "platform_app/apps/demo/tests/test_widgets.py",
                          "platform_app/apps/demo/tests/test_widgets_ui.py"}
    assert "csrf_field" in files["platform_app/apps/demo/templates/demo/widgets_list.html"]
    assert "hx-post" in files["platform_app/apps/demo/templates/demo/widgets_list.html"]
    for rel, src in files.items():
        if rel.endswith(".py"):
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
    for rel in ("models/tmp_flour_bin.py", "api/tmp_flour_bins.py", "admin/tmp_flour_bins.py", "ui/tmp_flour_bins.py",
                "tests/test_tmp_flour_bins.py", "tests/test_tmp_flour_bins_ui.py",
                "models/__init__.py", "api/__init__.py", "admin/__init__.py", "ui/__init__.py", "tests/__init__.py"):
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


def test_parse_ref_fields():
    f = parse_fields("recipe:ref,day:date,parent:ref?")
    assert [(x["column"], x["type"], x["optional"]) for x in f] == [
        ("recipe_id", "ref", False), ("day", "date", False), ("parent_id", "ref", True)]
    assert f[0]["target"]["Class"] == "Recipe" and f[0]["target"]["plural"] == "recipes"
    for bad in ("recipe_id:ref", "user:ref", "recipe:ref", "recipe:ref,recipe_id:int"):
        with pytest.raises(click.BadParameter):
            parse_fields(bad)


def test_render_refs_and_prefix():
    files = render(names("plan_entry"), parse_fields("recipe:ref,day:date,note:str?,cook:ref?"), "meals",
                   prefix="meal_", category="Meal Planner")
    for rel, src in files.items():
        if rel.endswith(".py"):
            ast.parse(src)
    model = files["platform_app/apps/meals/models/plan_entry.py"]
    api = files["platform_app/apps/meals/api/plan_entries.py"]
    admin = files["platform_app/apps/meals/admin/plan_entries.py"]
    tests = files["platform_app/apps/meals/tests/test_plan_entries.py"]
    assert '__tablename__ = "meal_plan_entries"' in model
    assert "from platform_app.apps.meals.models.recipe import Recipe" in model
    assert 'db.ForeignKey("meal_recipes.id", ondelete="CASCADE"), nullable=False, index=True)' in model
    assert 'db.ForeignKey("meal_cooks.id", ondelete="SET NULL"), nullable=True, index=True)' in model
    assert 'recipe = db.relationship(Recipe, backref=db.backref("plan_entries", cascade="all, delete-orphan"))' in model
    assert 'cook = db.relationship(Cook, backref="plan_entries")' in model
    # the API checks references against the current workspace and filters lists by them
    assert 'REFS = {"recipe_id": Recipe, "cook_id": Cook}' in api
    assert api.count("    _check_refs(data)\n") == 2 and "model.scoped()" in api
    assert "recipe_id = fields.Integer(required=True)" in api and "cook_id = fields.Integer(allow_none=True)" in api
    assert 'stmt = stmt.where(PlanEntry.recipe_id == args["recipe_id"])' in api
    assert 'url_prefix="/api/v1/plan-entries"' in api and '@requires_scope("plan_entries:write")' in api
    assert 'category="Meal Planner"' in admin and '"recipe_id"' in admin
    assert 'REF_KEYS = ("recipe_id", "cook_id",)' in tests
    assert '"recipe_id": make_row(Recipe, workspace_id=workspace_id).id' in tests
    assert "def test_references_stay_in_workspace(" in tests and "def test_token_scopes(" in tests
    assert "recipe_id" not in tests.split("CHANGED = ")[1].split("\n")[0]  # refs are never "changed"


def test_cli_reads_prefix_and_title_from_manifest(app, tmp_path, monkeypatch):
    _fake_repo(tmp_path, monkeypatch, apps=("demo", "pantry"))
    (tmp_path / "platform_app/apps/pantry/__init__.py").write_text(
        'from platform_app.core.manifest import AppManifest\n'
        'APP = AppManifest(name="pantry", title="Pantry Shelf", table_prefix="pan_")\n')
    runner = app.test_cli_runner()
    r = runner.invoke(args=["new-feature", "tmp_jar", "--app", "pantry", "--fields", "label:str", "--no-migration"])
    assert r.exit_code == 0, r.output
    base = tmp_path / "platform_app/apps/pantry"
    assert '__tablename__ = "pan_tmp_jars"' in (base / "models/tmp_jar.py").read_text()
    assert 'category="Pantry Shelf"' in (base / "admin/tmp_jars.py").read_text()
    r = runner.invoke(args=["new-feature", "tmp_lid", "--app", "pantry", "--fields", "jar:ref,size:int",
                            "--no-migration"])
    assert r.exit_code != 0 and "no model platform_app/apps/pantry/models/jar.py" in r.output
    r = runner.invoke(args=["new-feature", "tmp_lid", "--app", "pantry", "--fields", "tmp_jar:ref,size:int",
                            "--no-migration", "--prefix", "pan_"])
    assert r.exit_code == 0, r.output
    assert 'db.ForeignKey("pan_tmp_jars.id"' in (base / "models/tmp_lid.py").read_text()
    r = runner.invoke(args=["new-feature", "tmp_cap", "--app", "pantry", "--prefix", "Bad-", "--no-migration"])
    assert r.exit_code != 0 and "table prefix" in r.output


def test_make_row_fills_required_columns_and_parents(app, db, make_workspace):
    from platform_app.apps.demo.models import Product
    from platform_app.core.testing import make_row
    p = make_row(Product)
    assert p.id and p.name == "Sample" and p.price == 1.0 and p.workspace.slug == "default"
    other = make_workspace("other-ws")
    assert make_row(Product, workspace_id=other.id, name="Rye").workspace_id == other.id


def test_new_app_scaffolds_a_package_new_feature_can_extend(app, tmp_path, monkeypatch):
    import platform_app.core.app_generator as appgen
    _fake_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(appgen, "ROOT", str(tmp_path))
    runner = app.test_cli_runner()
    r = runner.invoke(args=["new-app", "tmp_pantry", "--title", "Pantry", "--description", "Shelves and jars",
                            "--prefix", "pan_", "--order", "150"])
    assert r.exit_code == 0, r.output
    base = tmp_path / "platform_app/apps/tmp_pantry"
    for rel in ("__init__.py", "views.py", "templates/tmp_pantry/home.html", "README.md", "tests/test_pages.py",
                "models/__init__.py", "api/__init__.py", "admin/__init__.py", "tests/__init__.py"):
        assert (base / rel).exists(), rel
    for rel in ("__init__.py", "views.py", "tests/test_pages.py"):
        ast.parse((base / rel).read_text())
    init = (base / "__init__.py").read_text()
    assert 'NavItem("Pantry", "tmp_pantry.home", login_required=True)' in init and "order=150" in init
    assert 'url_prefix="/tmp-pantry"' in (base / "views.py").read_text()
    assert '{% extends "base.html" %}' in (base / "templates/tmp_pantry/home.html").read_text()
    # new-feature picks up the manifest's prefix and title
    r = runner.invoke(args=["new-feature", "tmp_jar", "--app", "tmp_pantry", "--fields", "label:str",
                            "--no-migration"])
    assert r.exit_code == 0, r.output
    assert '__tablename__ = "pan_tmp_jars"' in (base / "models/tmp_jar.py").read_text()
    assert 'category="Pantry"' in (base / "admin/tmp_jars.py").read_text()
    # refuses an existing app, bad names and unsafe text
    assert runner.invoke(args=["new-app", "tmp_pantry"]).exit_code != 0
    for bad in (["new-app", "Bad-Name"], ["new-app", "core"], ["new-app", "class"],
                ["new-app", "tmp_x", "--title", 'say "hi"'], ["new-app", "tmp_x", "--prefix", "x"]):
        assert runner.invoke(args=bad).exit_code != 0, bad
    assert not (tmp_path / "platform_app/apps/tmp_x").exists()


def test_choice_fields():
    f = parse_fields("status:new|watching|passed,size:s|m?")
    assert [(x["type"], x["choices"], x["optional"]) for x in f] == [
        ("choice", ["new", "watching", "passed"], False), ("choice", ["s", "m"], True)]
    for bad in ("status:new", "status:a|a", "status:New|old", "status:a||b"):
        with pytest.raises(click.BadParameter):
            parse_fields(bad)
    files = render(names("listing"), parse_fields("title:str,status:new|watching|passed,size:s|m?"), "pantry")
    for rel, src in files.items():
        if rel.endswith(".py"):
            ast.parse(src)
    model, api = files["platform_app/apps/pantry/models/listing.py"], files["platform_app/apps/pantry/api/listings.py"]
    admin, tests = files["platform_app/apps/pantry/admin/listings.py"], files["platform_app/apps/pantry/tests/test_listings.py"]
    assert 'status = db.Column(db.String(40), nullable=False, default="new")' in model
    assert 'size = db.Column(db.String(40), nullable=True)' in model
    assert 'status = fields.String(load_default="new", validate=validate.OneOf(["new", "watching", "passed"]))' in api
    assert 'size = fields.String(allow_none=True, validate=validate.OneOf(["s", "m"]))' in api
    assert '"status": [("new", "new"), ("watching", "watching"), ("passed", "passed")]' in admin
    assert "def test_choices_are_validated(" in tests and 'r.json["status"] == "new"' in tests
    assert "SAMPLE = {\"title\": 'Sample', \"status\": 'new', \"size\": 's'}" in tests
