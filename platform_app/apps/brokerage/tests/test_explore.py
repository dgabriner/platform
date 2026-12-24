"""Explore the platform: a member signed in with phone and PIN reaches the other apps from the
brokerage home, view only (spec: docs/specs/ab1-explore-apps.md)."""
import re

from platform_app.core.extensions import db

SHOWCASE = ["commodities", "portfolio", "realestate", "opportunities", "meals", "projects", "worlddata"]


def _pin_login(client, brk, member):
    r = client.post("/brokerage/login", data={"phone": member.phone_e164, "pin": brk.PIN})
    assert r.status_code == 302


def _tiles(html):
    return re.findall(r'<a class="brk-app" href="([^"]+)" data-explore-app="([a-z0-9_]+)"', html)


def test_home_lists_the_seven_apps_in_order(client, brk):
    _pin_login(client, brk, brk.member("buyer"))
    html = client.get("/brokerage/").get_data(as_text=True)
    tiles = _tiles(html)
    assert [name for _, name in tiles] == SHOWCASE  # no brokerage, demo or land tile
    assert all(url == f"/{name}/" for url, name in tiles)
    assert "Explore the platform" in html


def test_every_role_sees_the_tiles(client, brk):
    for role in ("seller", "broker"):
        member = brk.member(role)
        _pin_login(client, brk, member)
        assert [n for _, n in _tiles(client.get("/brokerage/").get_data(as_text=True))] == SHOWCASE
        client.post("/brokerage/logout")


def test_each_app_opens_with_the_pin_session_and_links_back(client, brk):
    _pin_login(client, brk, brk.member("buyer"))
    for url, name in _tiles(client.get("/brokerage/").get_data(as_text=True)):
        r = client.get(url)
        assert r.status_code == 200, name
        assert 'href="/brokerage/" data-app="brokerage"' in r.get_data(as_text=True), name  # way back


def test_members_are_view_only_in_the_other_apps(client, brk):
    projects = db.metadata.tables["pb_projects"]  # by table, not import: apps never import apps
    _pin_login(client, brk, brk.member("seller"))
    r = client.post("/projects/projects", data={"name": "Should not save"})
    assert r.status_code == 403
    assert db.session.execute(db.select(projects.c.id).where(projects.c.name == "Should not save")).first() is None


def test_signed_out_visitors_get_no_tiles(client):
    r = client.get("/brokerage/", follow_redirects=True)
    assert "Explore the platform" not in r.get_data(as_text=True)


def test_tiles_follow_enabled_apps(app_with):
    a = app_with("brokerage,meals,demo")
    from platform_app.apps.brokerage import services
    services.create_member(phone="+14155550199", pin="2468", name="Buyer Person", role="buyer")
    db.session.commit()
    assert a.client.post("/brokerage/login", data={"phone": "+14155550199", "pin": "2468"}).status_code == 302
    assert [n for _, n in _tiles(a.client.get("/brokerage/").get_data(as_text=True))] == ["meals"]


def test_no_section_when_only_the_brokerage_is_enabled(app_with):
    a = app_with("brokerage")
    from platform_app.apps.brokerage import services
    services.create_member(phone="+14155550198", pin="2468", name="Buyer Person", role="buyer")
    db.session.commit()
    a.client.post("/brokerage/login", data={"phone": "+14155550198", "pin": "2468"})
    html = a.client.get("/brokerage/").get_data(as_text=True)
    assert "Hi, Buyer" in html and "Explore the platform" not in html
