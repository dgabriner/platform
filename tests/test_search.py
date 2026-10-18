"""Search pages and API (P3.5): every app's main table, current workspace only, enabled apps
only, literal LIKE wildcards, minimum length, per-app cap, token scope, auth and the nav box."""
import importlib
from dataclasses import dataclass

import pytest

from platform_app.core.testing import make_row
from platform_app.core.workspaces import ensure_default_workspace


@dataclass
class Spec:
    app: str
    model: str
    col: str      # the title column (searched)
    home: str


SPECS = [
    Spec("commodities", "platform_app.apps.commodities.models.commodity:Commodity", "name", "/commodities/{id}"),
    Spec("portfolio", "platform_app.apps.portfolio.models.holding:Holding", "symbol", "/portfolio/holdings/{id}"),
    Spec("realestate", "platform_app.apps.realestate.models.property:Property", "name", "/realestate/{id}"),
    Spec("meals", "platform_app.apps.meals.models.recipe:Recipe", "name", "/meals/recipes/{id}"),
    Spec("projects", "platform_app.apps.projects.models.project:Project", "name", "/projects/{id}"),
    Spec("demo", "platform_app.apps.demo.models.greeting:Greeting", "name", "/"),
    # World Data theses deep-link; {id} filled from the seeded row in the finds test.
    Spec("worlddata", "platform_app.apps.worlddata.models.thesis:Thesis", "title",
         "/worlddata/theses/{id}"),
]
by_app = pytest.mark.parametrize("spec", SPECS, ids=[s.app for s in SPECS])
COMMODITY = SPECS[0]
DEMO = next(s for s in SPECS if s.app == "demo")
# search:read plus every table's own read scope (P3.5 review fix: tokens need both)
ALL_READ = ["search:read", "commodities:read", "holdings:read", "properties:read", "recipes:read",
            "projects:read", "greetings:read", "worlddata:read"]


def _model(spec):
    mod, cls = spec.model.split(":")
    return getattr(importlib.import_module(mod), cls)


def _row(spec, value, workspace=None):
    return make_row(_model(spec), workspace_id=(workspace or ensure_default_workspace()).id, **{spec.col: value})


def _api(client, q, headers=None):
    return client.get("/api/v1/search", query_string={"q": q}, headers=headers or {})


def _titles(resp, app=None):
    return [it["title"] for g in resp.json["results"] if app in (None, g["app"]) for it in g["items"]]


@by_app
def test_finds_rows_case_insensitively_on_page_and_api(spec, client, login, viewer, scoped_token):
    obj = _row(spec, "Zephyr Example")
    _row(spec, "Unrelated")
    login(viewer)
    page = client.get("/search", query_string={"q": "zEPHYR"}).get_data(as_text=True)
    assert f'data-search-app="{spec.app}"' in page and "Zephyr Example" in page and "Unrelated" not in page
    r = _api(client, "zephyr", scoped_token(ALL_READ))
    assert r.status_code == 200
    group = next(g for g in r.json["results"] if g["app"] == spec.app)
    expected_url = spec.home.format(id=obj.id)
    assert group["items"] == [{"id": obj.id, "type": group["label"], "title": "Zephyr Example",
                               "subtitle": group["items"][0]["subtitle"], "url": expected_url}]
    assert group["more"] is False


@by_app
def test_other_workspace_rows_never_appear(spec, client, login, make_user, make_workspace, scoped_token):
    other = make_workspace("other-ws")
    _row(spec, "Zephyr DefaultOnly")
    _row(spec, "Zephyr OtherOnly", workspace=other)
    login(make_user("outsider@test.local", "viewer", workspace=other))
    page = client.get("/search?q=zephyr").get_data(as_text=True)
    assert "Zephyr OtherOnly" in page and "Zephyr DefaultOnly" not in page
    r = _api(client, "zephyr", scoped_token(ALL_READ, ceiling="viewer", workspace=other))
    assert _titles(r) == ["Zephyr OtherOnly"]
    r = _api(client, "zephyr", scoped_token(ALL_READ))  # token pinned to the default workspace
    assert _titles(r) == ["Zephyr DefaultOnly"]


def test_disabled_app_rows_never_appear(app_with):
    on = app_with("demo,commodities")  # control: the commodity row is found while enabled
    _row(COMMODITY, "Zephyr Wheat")
    _row(DEMO, "Zephyr Greeting")
    on.login(on.user("viewer-on@test.local", "viewer"))
    body = on.client.get("/search?q=zephyr").get_data(as_text=True)
    assert "Zephyr Wheat" in body and "Zephyr Greeting" in body

    off = app_with("demo")
    _row(COMMODITY, "Zephyr Wheat")
    _row(DEMO, "Zephyr Greeting")
    viewer = off.user("viewer-off@test.local", "viewer")
    off.login(viewer)
    body = off.client.get("/search?q=zephyr").get_data(as_text=True)
    assert "Zephyr Greeting" in body and "Zephyr Wheat" not in body and 'data-search-app="commodities"' not in body
    r = off.client.get("/api/v1/search?q=zephyr")
    assert r.status_code == 200 and [g["app"] for g in r.json["results"]] == ["demo"]


@pytest.mark.parametrize("q", ["%%", "__", "%_", "\\\\", "_%"])
def test_wildcards_do_not_match_everything(q, client, login, viewer):
    for spec in SPECS:
        _row(spec, "Alpha")
        _row(spec, "Beta row")
    login(viewer)
    r = _api(client, q)
    assert r.status_code == 200 and r.json["results"] == []
    assert "Alpha" not in client.get("/search", query_string={"q": q}).get_data(as_text=True)


def test_wildcards_match_only_literally(client, login, viewer):
    _row(COMMODITY, "Rate 5% up")
    _row(COMMODITY, "Rate 50 up")
    _row(COMMODITY, "snake_case name")
    _row(COMMODITY, "snakeXcase name")
    _row(COMMODITY, "back\\slash")
    _row(COMMODITY, "backslash")
    login(viewer)
    assert _titles(_api(client, "5%")) == ["Rate 5% up"]
    assert _titles(_api(client, "e_c")) == ["snake_case name"]
    assert _titles(_api(client, "k\\s")) == ["back\\slash"]


def test_minimum_length(client, login, viewer):
    _row(COMMODITY, "a1 row")
    login(viewer)
    for q in ("a", " a ", ""):
        assert _api(client, q).status_code == 422
    page = client.get("/search?q=a").get_data(as_text=True)
    assert "data-search-too-short" in page and "a1 row" not in page
    assert _titles(_api(client, "a1")) == ["a1 row"]


def test_results_per_app_are_capped(client, login, viewer):
    for i in range(25):
        _row(COMMODITY, f"Zephyr {i:02d}")
    for i in range(20):
        _row(SPECS[1], f"Zephyr {i:02d}")
    login(viewer)
    groups = {g["app"]: g for g in _api(client, "zephyr").json["results"]}
    assert len(groups["commodities"]["items"]) == 20 and groups["commodities"]["more"] is True
    assert len(groups["portfolio"]["items"]) == 20 and groups["portfolio"]["more"] is False
    assert "more match" in client.get("/search?q=zephyr").get_data(as_text=True)


def test_api_scope(client, scoped_token):
    _row(COMMODITY, "Zephyr")
    assert _api(client, "zephyr", scoped_token(["search:read"], ceiling="viewer")).status_code == 200
    assert _api(client, "zephyr", scoped_token(["*:read"])).status_code == 200
    assert _api(client, "zephyr", scoped_token(["commodities:read"])).status_code == 403
    assert _api(client, "zephyr", scoped_token(["alerts:read"])).status_code == 403


def test_search_read_is_documented(client):
    spec = client.get("/openapi.json").json
    op = spec["paths"]["/api/v1/search"]["get"]
    assert op["x-required-scopes"] == ["search:read"]


def test_auth_required(client, login, make_user):
    _row(COMMODITY, "Zephyr Hidden")
    r = client.get("/search?q=zephyr")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    r = _api(client, "zephyr")
    assert r.status_code == 401 and "Zephyr" not in r.get_data(as_text=True)
    login(make_user("nobody@test.local", None))
    r = client.get("/search?q=zephyr")
    assert r.status_code == 403 and "Zephyr Hidden" not in r.get_data(as_text=True)


def test_nav_has_search_box_and_results_page_renders_with_nav(client, login, viewer):
    _row(COMMODITY, "Zephyr")
    assert 'action="/search"' not in client.get("/").get_data(as_text=True)  # anonymous: no box
    login(viewer)
    home = client.get("/commodities/").get_data(as_text=True)
    assert 'data-core-nav="search"' in home and 'action="/search"' in home and 'name="q"' in home
    page = client.get("/search", query_string={"q": "<b>zephyr</b>"}).get_data(as_text=True)
    assert 'data-core-nav="search"' in page and "Sign out" in page
    assert "<b>zephyr</b>" not in page and "&lt;b&gt;zephyr&lt;/b&gt;" in page
    page = client.get("/search?q=zephyr").get_data(as_text=True)
    assert 'value="zephyr"' in page and 'data-search-app="commodities"' in page


def test_empty_results_message(client, login, viewer):
    login(viewer)
    page = client.get("/search?q=nothinghere").get_data(as_text=True)
    assert "data-search-empty" in page
