"""Generator unit tests (rendering only — no files are written)."""
import ast

import click
import pytest

from app.generator import names, parse_fields, pluralize, render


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
    assert set(files) == {"app/models/widget.py", "app/api/widgets.py",
                          "app/admin/views/widgets.py", "tests/test_widgets.py"}
    for src in files.values():
        ast.parse(src)
    assert '__tablename__ = "widgets"' in files["app/models/widget.py"]
    assert 'url_prefix="/api/v1/widgets"' in files["app/api/widgets.py"]


def test_cli_writes_files_and_refuses_overwrite(app, tmp_path, monkeypatch):
    import app.generator as gen
    for d in ("app/models", "app/api", "app/admin/views", "tests"):
        (tmp_path / d).mkdir(parents=True)
    monkeypatch.setattr(gen, "ROOT", str(tmp_path))
    runner = app.test_cli_runner()
    r = runner.invoke(args=["new-feature", "gadget", "--fields", "title:str,qty:int", "--no-migration"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "app/api/gadgets.py").exists() and (tmp_path / "tests/test_gadgets.py").exists()
    r = runner.invoke(args=["new-feature", "gadget", "--no-migration"])
    assert r.exit_code != 0 and "Refusing to overwrite" in r.output
