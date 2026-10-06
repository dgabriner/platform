"""App manifests (apps/<name>/__init__.py: APP = AppManifest(...)) and the nav they drive."""
import pytest

from platform_app.core import registry
from platform_app.core.manifest import AppManifest, NavItem


def test_demo_manifest():
    m = registry.manifest("demo")
    assert m.name == "demo" and m.title == "Demo" and m.home_endpoint == "demo.home"
    assert [i.endpoint for i in m.nav] == ["demo.home"]


def test_manifest_defaults_and_nav_visibility(owner, driver):
    m = AppManifest(name="flour_mill")
    assert m.title == "Flour Mill" and m.nav == () and m.home_endpoint is None
    public, members, staff_only = NavItem("A", "x"), NavItem("B", "x", login_required=True), NavItem("C", "x", roles=("owner", "staff"))
    assert public.visible_to(None)
    assert not members.visible_to(None) and members.visible_to(driver)
    assert not staff_only.visible_to(driver) and staff_only.visible_to(owner)


def test_manifest_name_must_match_package(monkeypatch):
    pkg = registry.app_package("demo")
    monkeypatch.setattr(pkg, "APP", AppManifest(name="other"))
    with pytest.raises(ValueError):
        registry.manifest("demo")
    monkeypatch.setattr(pkg, "APP", {"name": "demo"})
    with pytest.raises(TypeError):
        registry.manifest("demo")


def test_nav_rendered_from_manifest(client):
    html = client.get("/login").data.decode()
    assert 'data-app="demo"' in html and ">Greetings</a>" in html


def test_home_link_from_manifest_and_override(app, client):
    assert 'class="brand" href="/"' in client.get("/login").data.decode()
    app.config["HOME_ENDPOINT"] = "auth.login"
    assert 'class="brand" href="/login"' in client.get("/login").data.decode()
    app.config["HOME_ENDPOINT"] = "missing.endpoint"
    assert 'class="brand" href="/"' in client.get("/login").data.decode()
