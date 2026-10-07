"""P3.5 review fix (Reviewer Medium): /api/v1/search only returns an app's rows when the token
also holds that app's own read scope. search:read alone opens no table."""
import importlib

import pytest

from platform_app.core.testing import make_row
from platform_app.core.workspaces import ensure_default_workspace

# app -> (model, searched title column, the table's read scope)
TABLES = {
    "commodities": ("platform_app.apps.commodities.models.commodity:Commodity", "name", "commodities:read"),
    "portfolio": ("platform_app.apps.portfolio.models.holding:Holding", "symbol", "holdings:read"),
    "realestate": ("platform_app.apps.realestate.models.property:Property", "name", "properties:read"),
    "meals": ("platform_app.apps.meals.models.recipe:Recipe", "name", "recipes:read"),
    "projects": ("platform_app.apps.projects.models.project:Project", "name", "projects:read"),
    "demo": ("platform_app.apps.demo.models.greeting:Greeting", "name", "greetings:read"),
    "worlddata": ("platform_app.apps.worlddata.models.thesis:Thesis", "title", "worlddata:read"),
}


@pytest.fixture()
def rows(app):
    """One searchable row per app table; World Data also seeds Claim and Evidence so every
    search source for that app is covered (same worlddata:read scope)."""
    from platform_app.apps.worlddata.models.claim import Claim
    from platform_app.apps.worlddata.models.evidence import Evidence
    ws = ensure_default_workspace()
    for app_name, (path, col, _scope) in TABLES.items():
        mod, cls = path.split(":")
        row = make_row(getattr(importlib.import_module(mod), cls), workspace_id=ws.id,
                       **{col: f"Zephyr {app_name}"})
        if app_name == "worlddata":
            make_row(Claim, workspace_id=ws.id, thesis_id=row.id,
                     text=f"Zephyr {app_name} claim")
            make_row(Evidence, workspace_id=ws.id, thesis_id=row.id,
                     title=f"Zephyr {app_name} evidence")


def _apps(client, headers):
    r = client.get("/api/v1/search", query_string={"q": "zephyr"}, headers=headers)
    assert r.status_code == 200, r.get_data(as_text=True)
    return r, {g["app"] for g in r.json["results"]}


def test_search_read_plus_one_app_scope_sees_only_that_app(client, rows, scoped_token):
    r, apps = _apps(client, scoped_token(["search:read", "commodities:read"], ceiling="viewer"))
    assert apps == {"commodities"}
    body = r.get_data(as_text=True)
    for other in ("portfolio", "realestate", "meals", "projects", "demo"):
        assert f"Zephyr {other}" not in body


def test_search_read_alone_sees_nothing(client, rows, scoped_token):
    r, apps = _apps(client, scoped_token(["search:read"], ceiling="viewer"))
    assert apps == set() and r.json == {"query": "zephyr", "results": []}


@pytest.mark.parametrize("app_name", sorted(TABLES))
def test_each_table_needs_its_own_read_scope(client, rows, scoped_token, app_name):
    _r, apps = _apps(client, scoped_token(["search:read", TABLES[app_name][2]], ceiling="viewer"))
    assert apps == {app_name}


def test_every_read_scope_sees_everything(client, rows, scoped_token):
    scopes = ["search:read"] + [s for _p, _c, s in TABLES.values()]
    r, apps = _apps(client, scoped_token(scopes, ceiling="viewer"))
    assert apps == set(TABLES)
    body = r.get_data(as_text=True)
    assert "Zephyr worlddata claim" in body and "Zephyr worlddata evidence" in body
    _r, apps = _apps(client, scoped_token(["*:read"], ceiling="viewer"))
    assert apps == set(TABLES)


def test_session_users_are_unchanged(client, rows, login, viewer):
    login(viewer)
    _r, apps = _apps(client, {})
    assert apps == set(TABLES)
    page = client.get("/search?q=zephyr").get_data(as_text=True)
    assert all(f'data-search-app="{a}"' in page for a in TABLES)


def test_source_scope_must_be_a_concrete_read_scope(app):
    from platform_app.apps.demo.models.greeting import Greeting
    from platform_app.core.search import SearchSource
    for bad in ("greetings:write", "*:read", "nonsense"):
        with pytest.raises(ValueError):
            SearchSource(app="demo", label="G", model=Greeting, columns=("name",), title="name",
                         endpoint="demo.home", scope=bad).check()
