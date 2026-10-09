"""Admin create/edit forms include SQLAlchemy Float columns.

Flask-Admin 2.2 converts Numeric by class name. SQLAlchemy 2.1 Float does not subclass
Numeric, so those columns were omitted. OwnerModelView's converter puts a number field
on every view. Nullable columns take a blank (the empty string a browser sends) as None.
"""
import re

import pytest

from sqlalchemy import DOUBLE_PRECISION
from sqlalchemy import REAL
from sqlalchemy import Double
from sqlalchemy import Float
from sqlalchemy import Numeric
from sqlalchemy import inspect as sa_inspect
from wtforms import DecimalField
from wtforms import FloatField

from platform_app.apps.demo.models.product import Product
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.projects.models.project import Project
from platform_app.apps.realestate.models.watch_area import WatchArea
from platform_app.core.admin import OwnerModelView
from platform_app.core.admin.converter import FloatModelConverter
from platform_app.core.workspaces import ensure_default_workspace


def _column(type_):
    return type("Col", (), {"type": type_()})()


def test_converter_matches_float_family_and_still_matches_numeric():
    conv = FloatModelConverter(None, None)
    for type_ in (Float, Double, REAL, DOUBLE_PRECISION):
        assert conv.get_converter(_column(type_)) is not None, type_
    assert conv.get_converter(_column(Numeric)).__name__ == "handle_decimal_types"


def test_asdecimal_float_uses_a_decimal_field():
    conv = FloatModelConverter(None, None)
    column = type("Col", (), {"type": Float(asdecimal=True)})()
    field = conv.handle_float_types(column=column, field_args={"validators": [], "filters": []})
    assert field.field_class is DecimalField
    assert field.kwargs["places"] is None


def _float_names(view):
    """Float columns Flask-Admin would put on the form (not pk, fk, excluded, or outside form_columns)."""
    only = set(view.form_columns) if view.form_columns else None
    excluded = set(view.form_excluded_columns or ())
    names = []
    for prop in sa_inspect(view.model).column_attrs:
        cols = list(prop.columns)
        if len(cols) != 1:
            continue
        col = cols[0]
        if not isinstance(col.type, Float):
            continue
        if prop.key in excluded or col.primary_key or col.foreign_keys:
            continue
        if only is not None and prop.key not in only:
            continue
        names.append(prop.key)
    return names


def test_every_registered_admin_view_has_a_field_for_each_float_column(app):
    admin = app.extensions["admin"][0]
    views = [v for v in admin._views if isinstance(v, OwnerModelView)]
    assert views
    found = set()
    missing = []
    for view in views:
        form = view.scaffold_form()
        for name in _float_names(view):
            found.add(f"{view.endpoint}.{name}")
            field = getattr(form, name, None)
            if field is None or not issubclass(field.field_class, (FloatField, DecimalField)):
                missing.append(f"{view.endpoint}.{name}")
    assert missing == []
    # the views called out when this was parked, plus the watch area that used to special-case it
    assert {
        "admin_products.price",
        "admin_commodities.alert_above",
        "admin_commodities.alert_below",
        "admin_holdings.quantity",
        "admin_holdings.cost_basis",
        "admin_holdings.target_weight",
        "admin_scenarios.rate_change_pct",
        "admin_scenarios.inflation_pct",
        "admin_pf_transactions.quantity",
        "admin_properties.price",
        "admin_properties.acreage",
        "admin_re_watch_areas.radius_miles",
        "admin_re_watch_areas.max_price",
        "admin_projects.budget",
        "admin_projects.budget_spent",
        "admin_tasks.estimate_hours",
        "admin_tasks.hours_spent",
        "admin_re_changes.price",
    } <= found


def _csrf(client, url):
    page = client.get(url).get_data(as_text=True)
    return re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', page).group(1), page


def _ws():
    return str(ensure_default_workspace().id)


def test_product_price_create_and_edit(client, login, owner, db):
    login(owner)
    new = "/admin/admin_products/new/"
    token, page = _csrf(client, new)
    assert 'name="price"' in page and 'type="number"' in page and 'step="any"' in page
    assert client.post(new, data={"csrf_token": token, "name": "Rye loaf", "price": "12.5",
                                  "workspace": _ws()}).status_code == 302
    product = db.session.execute(db.select(Product)).scalar_one()
    assert product.price == 12.5
    edit = f"/admin/admin_products/edit/?id={product.id}"
    assert client.post(edit, data={"csrf_token": _csrf(client, edit)[0], "name": "Rye loaf",
                                   "price": "9.25", "workspace": _ws()}).status_code == 302
    db.session.expire_all()
    assert db.session.get(Product, product.id).price == 9.25
    # required: a blank does not wipe the price
    refused = client.post(edit, data={"csrf_token": _csrf(client, edit)[0], "name": "Rye loaf",
                                      "price": "", "workspace": _ws()}, follow_redirects=True)
    assert refused.status_code == 200
    db.session.expire_all()
    assert db.session.get(Product, product.id).price == 9.25


def test_project_budget_blank_saves_none_and_zero_stays_zero(client, login, owner, db):
    login(owner)
    new = "/admin/admin_projects/new/"
    assert client.post(new, data={"csrf_token": _csrf(client, new)[0], "name": "Oven", "status": "idea",
                                  "budget": "0", "budget_spent": "", "workspace": _ws()}).status_code == 302
    project = db.session.execute(db.select(Project)).scalar_one()
    assert project.budget == 0.0 and project.budget_spent is None
    edit = f"/admin/admin_projects/edit/?id={project.id}"
    assert client.post(edit, data={"csrf_token": _csrf(client, edit)[0], "name": "Oven", "status": "active",
                                   "budget": "40.5", "budget_spent": "10", "workspace": _ws()}).status_code == 302
    db.session.expire_all()
    project = db.session.get(Project, project.id)
    assert project.budget == 40.5 and project.budget_spent == 10.0 and project.status == "active"
    assert client.post(edit, data={"csrf_token": _csrf(client, edit)[0], "name": "Oven", "status": "active",
                                   "budget": "", "budget_spent": "", "workspace": _ws()}).status_code == 302
    db.session.expire_all()
    project = db.session.get(Project, project.id)
    assert project.budget is None and project.budget_spent is None


def test_holding_blank_cost_basis_and_target_weight_validator(client, login, owner, db):
    """The model's target_weight check still runs on the value the form parsed."""
    login(owner)
    new = "/admin/admin_holdings/new/"
    base = {"symbol": "WHEAT", "quantity": "2", "cost_basis": "", "workspace": _ws()}
    bad = client.post(new, data={**base, "target_weight": "150", "csrf_token": _csrf(client, new)[0]},
                      follow_redirects=True)
    assert bad.status_code == 200
    assert "target weight must be a percent from 0 to 100" in bad.get_data(as_text=True)
    assert db.session.execute(db.select(db.func.count(Holding.id))).scalar() == 0
    assert client.post(new, data={**base, "target_weight": "25", "csrf_token": _csrf(client, new)[0]}).status_code == 302
    holding = db.session.execute(db.select(Holding)).scalar_one()
    assert holding.quantity == 2.0 and holding.cost_basis is None and holding.target_weight == 25.0
    edit = f"/admin/admin_holdings/edit/?id={holding.id}"
    assert client.post(edit, data={**base, "target_weight": "", "cost_basis": "3.5",
                                   "csrf_token": _csrf(client, edit)[0]}).status_code == 302
    db.session.expire_all()
    holding = db.session.get(Holding, holding.id)
    assert holding.target_weight is None and holding.cost_basis == 3.5


def test_watch_area_blank_limit_saves_none(client, login, owner, db):
    """check_area still runs, and a blank optional limit is stored as None."""
    login(owner)
    new = "/admin/admin_re_watch_areas/new/"
    form = {"name": "Blank limit (fake)", "center_lat": "37.7749", "center_lon": "-122.4194",
            "radius_miles": "150", "max_price": "", "min_acreage": "", "max_price_per_acre": "",
            "workspace": _ws(), "enabled": "y"}
    assert client.post(new, data={**form, "csrf_token": _csrf(client, new)[0]}).status_code == 302
    area = db.session.execute(db.select(WatchArea)).scalar_one()
    assert area.radius_miles == 150.0
    assert area.max_price is None and area.min_acreage is None and area.max_price_per_acre is None


def test_converter_attaches_finite_to_every_number_field():
    from sqlalchemy import Column
    from platform_app.core.numbers import Finite
    conv = FloatModelConverter(None, None)
    for type_ in (Float, Double, REAL, DOUBLE_PRECISION, Numeric, lambda: Float(asdecimal=True)):
        column = Column("n", type_())
        args = {"validators": [], "filters": []}
        field = conv.get_converter(column)(column=column, field_args=args)
        assert field.field_class in (FloatField, DecimalField) or issubclass(field.field_class, FloatField)
        finites = [v for v in field.kwargs["validators"] if isinstance(v, Finite)]
        assert len(finites) == 1, type_


def test_every_registered_admin_number_field_has_finite(app):
    from platform_app.core.numbers import Finite
    admin = app.extensions["admin"][0]
    checked = 0
    for view in (v for v in admin._views if isinstance(v, OwnerModelView)):
        form = view.scaffold_form()
        for name in dir(form):
            unbound = getattr(form, name, None)
            cls = getattr(unbound, "field_class", None)
            if cls is None or not issubclass(cls, (FloatField, DecimalField)):
                continue
            checked += 1
            assert any(isinstance(v, Finite) for v in unbound.kwargs.get("validators", [])), \
                f"{view.endpoint}.{name}"
    assert checked >= 18


@pytest.mark.parametrize("bad", ["nan", "NaN", "inf", "-inf", "Infinity", "1e400"])
def test_admin_refuses_non_finite_price(client, login, owner, db, bad):
    login(owner)
    new = "/admin/admin_products/new/"
    resp = client.post(new, data={"csrf_token": _csrf(client, new)[0], "name": "Rye loaf", "price": bad,
                                  "workspace": _ws()}, follow_redirects=True)
    assert resp.status_code == 200
    assert "must be a finite number" in resp.get_data(as_text=True)
    assert db.session.execute(db.select(db.func.count(Product.id))).scalar() == 0


@pytest.mark.parametrize("bad", ["nan", "inf", "1e400"])
def test_admin_refuses_non_finite_nullable_budget(client, login, owner, db, bad):
    login(owner)
    new = "/admin/admin_projects/new/"
    resp = client.post(new, data={"csrf_token": _csrf(client, new)[0], "name": "Oven", "status": "idea",
                                  "budget": bad, "budget_spent": "", "workspace": _ws()}, follow_redirects=True)
    assert resp.status_code == 200
    assert "must be a finite number" in resp.get_data(as_text=True)
    assert db.session.execute(db.select(db.func.count(Project.id))).scalar() == 0
