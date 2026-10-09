"""Per-app CSV export (P3.3): page and API routes, columns, workspace isolation, auth, disabled
apps, scoped tokens and empty tables, for the main table of every app."""
import csv
import io
from dataclasses import dataclass

import pytest

from platform_app.core.testing import make_row
from platform_app.core.workspaces import ensure_default_workspace


@dataclass
class Spec:
    app: str
    home: str          # the app's main page (carries the Export CSV link)
    page: str          # page export route
    api: str           # API export route
    scope: str         # token scope for the API route
    table: str         # table part of the file name
    model: str         # dotted path of the model
    text_col: str      # a text column used for the formula and isolation checks
    columns: tuple


SPECS = [
    Spec("commodities", "/commodities/", "/commodities/export", "/api/v1/commodities/export",
         "commodities:read", "commodities", "platform_app.apps.commodities.models.commodity:Commodity", "name",
         ("id", "name", "category", "unit", "series_source", "series_key", "series_id", "watching",
          "alert_above", "alert_below", "notes", "created_at", "updated_at")),
    Spec("portfolio", "/portfolio/", "/portfolio/holdings/export", "/api/v1/holdings/export",
         "holdings:read", "holdings", "platform_app.apps.portfolio.models.holding:Holding", "symbol",
         ("id", "symbol", "name", "account", "quantity", "cost_basis", "series_id", "target_weight",
          "notes", "created_at", "updated_at")),
    Spec("realestate", "/realestate/", "/realestate/export", "/api/v1/properties/export",
         "properties:read", "properties", "platform_app.apps.realestate.models.property:Property", "name",
         ("id", "name", "status", "address", "county", "state", "price", "acreage", "drive_minutes",
          "latitude", "longitude", "listing_url", "down_payment_pct", "loan_rate_pct", "loan_term_years",
          "notes", "created_at", "updated_at")),
    Spec("meals", "/meals/", "/meals/recipes/export", "/api/v1/recipes/export",
         "recipes:read", "recipes", "platform_app.apps.meals.models.recipe:Recipe", "name",
         ("id", "name", "servings", "prep_minutes", "tags", "ingredients", "instructions",
          "created_at", "updated_at")),
    Spec("projects", "/projects/", "/projects/projects/export", "/api/v1/projects/export",
         "projects:read", "projects", "platform_app.apps.projects.models.project:Project", "name",
         ("id", "name", "area", "status", "description", "target_date", "budget", "budget_spent",
          "created_at", "updated_at")),
    Spec("demo", "/", "/greetings/export", "/api/v1/greetings/export",
         "greetings:read", "greetings", "platform_app.apps.demo.models.greeting:Greeting", "name",
         ("id", "name", "message", "author_id", "created_at", "updated_at")),
]
IDS = [s.app for s in SPECS]
by_app = pytest.mark.parametrize("spec", SPECS, ids=IDS)


def _model(spec):
    import importlib
    mod, cls = spec.model.split(":")
    return getattr(importlib.import_module(mod), cls)


def _rows(resp):
    return list(csv.reader(io.StringIO(resp.get_data(as_text=True))))


def _col(rows, name):
    i = rows[0].index(name)
    return [r[i] for r in rows[1:]]


@by_app
def test_columns_header_and_filename(spec, client, login, viewer):
    make_row(_model(spec), workspace_id=ensure_default_workspace().id, **{spec.text_col: "Alpha"})
    login(viewer)
    r = client.get(spec.page)
    assert r.status_code == 200 and r.mimetype == "text/csv"
    rows = _rows(r)
    assert tuple(rows[0]) == spec.columns
    assert "workspace_id" not in rows[0]
    assert _col(rows, spec.text_col) == ["Alpha"]
    cd = r.headers["Content-Disposition"]
    assert cd.startswith(f'attachment; filename="{spec.app}-{spec.table}-') and cd.endswith('.csv"')
    assert len(cd) == len(f'attachment; filename="{spec.app}-{spec.table}-2026-10-06.csv"')


@by_app
def test_formula_cells_are_escaped(spec, client, login, member):
    make_row(_model(spec), workspace_id=ensure_default_workspace().id, **{spec.text_col: "=HYPERLINK(1)"})
    make_row(_model(spec), workspace_id=ensure_default_workspace().id, **{spec.text_col: "@SUM(A1)"})
    login(member)
    assert _col(_rows(client.get(spec.page)), spec.text_col) == ["'=HYPERLINK(1)", "'@SUM(A1)"]


@by_app
def test_empty_table_gives_header_row(spec, client, login, viewer, scoped_token):
    login(viewer)
    assert _rows(client.get(spec.page)) == [list(spec.columns)]
    assert _rows(client.get(spec.api, headers=scoped_token([spec.scope]))) == [list(spec.columns)]


@by_app
def test_home_page_links_to_export(spec, client, login, viewer):
    login(viewer)
    html = client.get(spec.home).get_data(as_text=True)
    assert f'href="{spec.page}"' in html and "Export CSV" in html


@by_app
def test_other_workspace_sees_only_its_own_rows(spec, client, login, make_user, make_workspace):
    other = make_workspace("other-ws")
    make_row(_model(spec), workspace_id=ensure_default_workspace().id, **{spec.text_col: "DefaultSecret"})
    make_row(_model(spec), workspace_id=other.id, **{spec.text_col: "OtherRow"})
    outsider = make_user("outsider@test.local", "member", workspace=other)
    login(outsider)
    body = client.get(spec.page).get_data(as_text=True)
    assert "DefaultSecret" not in body and _col(_rows(client.get(spec.page)), spec.text_col) == ["OtherRow"]
    # the API refuses a workspace the user is not in, never answering with its rows
    r = client.get(spec.api, headers={"X-Workspace": str(ensure_default_workspace().id)})
    assert r.status_code == 403 and "DefaultSecret" not in r.get_data(as_text=True)


@by_app
def test_api_token_is_pinned_to_its_workspace(spec, client, make_workspace, scoped_token):
    other = make_workspace("other-ws")
    make_row(_model(spec), workspace_id=ensure_default_workspace().id, **{spec.text_col: "DefaultSecret"})
    make_row(_model(spec), workspace_id=other.id, **{spec.text_col: "OtherRow"})
    h = scoped_token([spec.scope], ceiling="viewer", workspace=other)
    r = client.get(spec.api, headers=h)
    assert r.status_code == 200 and r.mimetype == "text/csv"
    assert _col(_rows(r), spec.text_col) == ["OtherRow"]
    r = client.get(spec.api, headers={**h, "X-Workspace": str(ensure_default_workspace().id)})
    assert r.status_code == 403 and "DefaultSecret" not in r.get_data(as_text=True)


@by_app
def test_auth_required(spec, client, make_user):
    make_row(_model(spec), workspace_id=ensure_default_workspace().id, **{spec.text_col: "Hidden"})
    r = client.get(spec.page)
    assert r.status_code in (302, 401) and "Hidden" not in r.get_data(as_text=True)
    if r.status_code == 302:
        assert "/login" in r.headers["Location"]
    r = client.get(spec.api)
    assert r.status_code == 401 and "Hidden" not in r.get_data(as_text=True)


@by_app
def test_signed_in_without_membership_is_refused(spec, client, login, make_user):
    make_row(_model(spec), workspace_id=ensure_default_workspace().id, **{spec.text_col: "Hidden"})
    login(make_user("nobody@test.local", None))
    r = client.get(spec.page)
    assert r.status_code == 403 and "Hidden" not in r.get_data(as_text=True)


@by_app
def test_api_scoped_token(spec, client, scoped_token):
    make_row(_model(spec), workspace_id=ensure_default_workspace().id, **{spec.text_col: "Alpha"})
    r = client.get(spec.api, headers=scoped_token([spec.scope], ceiling="viewer"))
    assert r.status_code == 200 and tuple(_rows(r)[0]) == spec.columns
    assert _col(_rows(r), spec.text_col) == ["Alpha"]
    assert r.headers["Content-Disposition"].startswith(f'attachment; filename="{spec.app}-{spec.table}-')
    assert client.get(spec.api, headers=scoped_token(["alerts:read"])).status_code == 403
    assert client.get(spec.api, headers=scoped_token(["*:read"])).status_code == 200


@by_app
def test_disabled_app_export_is_404(spec, app_with):
    other_app = "demo" if spec.app != "demo" else "commodities"
    on = app_with(spec.app)  # control: the same routes answer while the app is enabled
    on.login(on.user("owner-enabled@test.local", "owner"))
    assert on.client.get(spec.page).status_code == 200
    built = app_with(other_app)
    owner = built.user("owner-disabled@test.local", "owner")
    built.login(owner)
    assert built.client.get(spec.page).status_code == 404
    assert built.client.get(spec.api).status_code == 404
