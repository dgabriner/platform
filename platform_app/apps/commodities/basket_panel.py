"""Assemble the bakery basket trends and the SourFlour cost panel."""
from datetime import date

from platform_app.apps.commodities.models.recipe_line import RECIPE_NAME, RecipeLine
from platform_app.apps.commodities.recipe_cost import indexed_trends, recipe_cost
from platform_app.core.extensions import db
from platform_app.core.ui.chartjson import chart_json


def basket_panel(commodities, *, as_of=None):
    """Recipe cost, indexed trend chart, and whether the page is showing fixtures."""
    as_of = as_of or date.today()
    stored = db.session.execute(
        RecipeLine.scoped().order_by(RecipeLine.id).limit(40)).scalars().all()
    points = _points(_series_ids(commodities, stored))
    priced = []
    for line in stored:
        series_id = line.commodity.series_id if line.commodity is not None else None
        priced.append(_Priced(line, points.get(series_id, [])))
    cost = recipe_cost(priced, as_of)
    named = []
    for line in stored:
        series_id = line.commodity.series_id if line.commodity is not None else None
        series_points = points.get(series_id)
        if series_points:
            named.append({"name": line.ingredient_name, "points": series_points})
    return {
        "recipe_name": RECIPE_NAME,
        "lines": stored,
        "cost": cost,
        "chart_json": chart_json(indexed_trends(named)),
        "fixture": _fixture(commodities, stored),
        "as_of": as_of.isoformat(),
    }


class _Priced:
    def __init__(self, line, points):
        self.ingredient_name = line.ingredient_name
        self.weight = line.weight
        self.points = points


def _series_ids(commodities, lines):
    ids = {c.series_id for c in commodities if c.series_id}
    for line in lines:
        if line.commodity is not None and line.commodity.series_id:
            ids.add(line.commodity.series_id)
    return ids


def _points(series_ids):
    from platform_app.core.models import Observation
    if not series_ids:
        return {}
    rows = db.session.execute(
        db.select(Observation.series_id, Observation.date, Observation.value)
        .where(Observation.series_id.in_(series_ids))
        .order_by(Observation.series_id, Observation.date)).all()
    grouped = {}
    for series_id, day, value in rows:
        grouped.setdefault(series_id, []).append((day, value))
    return grouped


def _fixture(commodities, lines) -> bool:
    for row in list(commodities) + [line.commodity for line in lines if line.commodity is not None]:
        if "(fake)" in f"{getattr(row, 'name', '')}".lower():
            return True
    ids = _series_ids(commodities, lines)
    if not ids:
        return False
    from platform_app.core.models import Series
    sources = db.session.execute(db.select(Series.source).where(Series.id.in_(ids))).scalars()
    return any((source or "").lower() == "fake" for source in sources)
