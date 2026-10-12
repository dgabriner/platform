"""Basket trends, year change, SourFlour cost math, and the basket page."""
from datetime import date, timedelta
from types import SimpleNamespace

from platform_app.apps.commodities.models.recipe_line import RecipeLine
from platform_app.apps.commodities.recipe_cost import indexed_trends, recipe_cost, shocked_cost


def _seed(db):
    from platform_app.apps.commodities import seed
    from platform_app.core.data.fake_seed import ensure_fake_series
    ensure_fake_series(commit=True)
    seed()
    db.session.commit()


def test_basket_shows_trends_year_and_sourflour(client, login, viewer, db):
    _seed(db)
    login(viewer)
    html = client.get("/commodities/basket").get_data(as_text=True)
    assert "data-basket-semantics" in html
    assert "category filter" in html
    assert "not a cost-share or weighted index" in html
    assert "no basket weight" in html
    assert "data-sourflour-cost" in html
    assert "data-fixture-badge" in html
    assert "Fixture data is for test and demo only" in html
    assert "data-line-chart" in html
    assert "data-basket-trends" in html
    assert "<th>Year</th>" in html
    assert "What this means for SourFlour costs" in html


def test_member_updates_recipe_weight(client, login, member, db):
    _seed(db)
    login(member)
    line = db.session.execute(
        db.select(RecipeLine).where(RecipeLine.ingredient_name == "Flour")).scalar_one()
    response = client.post(
        "/commodities/basket/weights",
        data={f"weight_{line.id}": "12"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    db.session.refresh(line)
    assert line.weight == 12


def test_recipe_week_percent_skips_lines_without_a_prior():
    as_of = date(2026, 6, 15)
    prior = as_of - timedelta(days=7)

    def points(now, old=None):
        rows = []
        if old is not None:
            rows.append((prior, old))
        rows.append((as_of, now))
        return rows

    lines = [
        SimpleNamespace(ingredient_name="Flour", weight=10, points=points(20, 16)),
        SimpleNamespace(ingredient_name="Butter", weight=4, points=points(3, 2)),
        SimpleNamespace(ingredient_name="Sugar", weight=2, points=points(1, 1)),
        SimpleNamespace(ingredient_name="Eggs", weight=2, points=points(2.5)),
        SimpleNamespace(ingredient_name="Bad", weight=float("nan"), points=points(9, 9)),
    ]
    cost = recipe_cost(lines, as_of)
    assert cost["current"] == 219
    assert cost["periods"]["week"]["now"] == 214
    assert cost["periods"]["week"]["prior"] == 170
    assert cost["periods"]["week"]["pct"] == 25.88
    assert cost["periods"]["week"]["excluded"] == 1


def test_shocked_cost_refuses_out_of_range():
    assert shocked_cost(200, 10) == 220
    assert shocked_cost(200, float("nan")) is None
    assert shocked_cost(200, 501) is None


def test_indexed_trend_rebases_the_first_week_to_100():
    start = date(2026, 1, 5)
    lines = indexed_trends([{
        "name": "Flour",
        "points": [(start, 20), (start + timedelta(days=7), 22)],
    }])
    assert lines[0]["name"] == "Flour"
    assert lines[0]["points"][0]["value"] == 100
    assert lines[0]["points"][1]["value"] == 110

