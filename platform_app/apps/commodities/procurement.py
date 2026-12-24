"""Procurement workbench: inflation, coverage, mill economics, recipe sensitivity.

Every suggestion carries assumptions, source, and the formula. Nothing here places an order.
"""
from __future__ import annotations

from datetime import date

from platform_app.apps.commodities.intel import intelligence_row, series_points
from platform_app.apps.commodities.quotes import compare_quote
from platform_app.apps.commodities.recipe_cost import recipe_cost, shocked_cost
from platform_app.apps.commodities.units import price_per_unit
from platform_app.core.extensions import db
from platform_app.core.numbers import finite


def mill_versus_flour(profile) -> dict | None:
    """Cost of milling wheat berries versus buying commercial flour, per lb of flour."""
    flour_lb = finite(profile.flour_lb_month)
    extraction = finite(profile.extraction_rate)
    wheat_price = finite(profile.wheat_price_per_lb)
    flour_price = finite(profile.flour_price_per_lb)
    kwh_price = finite(profile.electricity_price_per_kwh)
    transport_rate = finite(profile.transport_per_wheat_lb)
    kwh_per_lb = finite(profile.kwh_per_flour_lb)
    labor_hours = finite(profile.labor_hours_per_flour_lb)
    labor_rate = finite(profile.labor_rate)
    maintenance_rate = finite(profile.maintenance_per_flour_lb)
    equipment_cost = finite(profile.equipment_cost)
    equipment_life = finite(profile.equipment_life_lb)
    throughput = finite(profile.throughput_lb_hour)
    needed = (
        flour_lb, extraction, wheat_price, flour_price, kwh_price, transport_rate, kwh_per_lb,
        labor_hours, labor_rate, maintenance_rate, equipment_cost, equipment_life, throughput,
    )
    if None in needed:
        return None
    if extraction <= 0 or flour_lb <= 0 or equipment_life <= 0 or throughput <= 0:
        return None
    wheat_lb = flour_lb / extraction
    wheat_cost = wheat_lb * wheat_price
    transport = wheat_lb * transport_rate
    electricity = flour_lb * kwh_per_lb * kwh_price
    labor = flour_lb * labor_hours * labor_rate
    maintenance = flour_lb * maintenance_rate
    equipment = flour_lb * (equipment_cost / equipment_life)
    mill_total = wheat_cost + transport + electricity + labor + maintenance + equipment
    buy_total = flour_lb * flour_price
    hours = flour_lb / throughput
    mill_per_lb = mill_total / flour_lb
    return {
        "flour_lb": flour_lb,
        "wheat_lb": wheat_lb,
        "hours": hours,
        "terms": {
            "wheat": wheat_cost,
            "transport": transport,
            "electricity": electricity,
            "labor": labor,
            "maintenance": maintenance,
            "equipment": equipment,
        },
        "mill_total": round(mill_total, 2),
        "buy_total": round(buy_total, 2),
        "mill_per_lb": mill_per_lb,
        "buy_per_lb": flour_price,
        "advantage_per_lb": flour_price - mill_per_lb,
        "formula": (
            "mill $/lb = (wheat_lb * wheat_price + wheat_lb * transport + flour_lb * kwh * power "
            "+ flour_lb * labor_hours * wage + flour_lb * maintenance + flour_lb * equipment/life) / flour_lb; "
            "wheat_lb = flour_lb / extraction_rate"
        ),
        "assumptions": [
            f"extraction rate {extraction:g}",
            f"throughput {profile.throughput_lb_hour:g} lb flour/hour",
            f"equipment {profile.equipment_cost:g} over {profile.equipment_life_lb:g} lb",
            f"electricity {profile.kwh_per_flour_lb:g} kWh/lb at {kwh_price:g}/kWh",
            f"labor {profile.labor_hours_per_flour_lb:g} h/lb at {profile.labor_rate:g}/h",
            "Bran credit is not included.",
            "Wheat and flour prices must be on a per-lb basis and the same currency.",
        ],
    }


def coverage_row(consumption, commodity) -> dict | None:
    monthly = finite(consumption.monthly_qty)
    inventory = finite(consumption.inventory_qty) or 0.0
    if monthly is None or monthly <= 0:
        return None
    days = round(inventory / monthly * 30.0, 1)
    return {
        "commodity": commodity,
        "monthly_qty": monthly,
        "unit": consumption.unit,
        "inventory_qty": inventory,
        "coverage_days": days,
        "purchase_every_days": consumption.purchase_every_days,
        "formula": f"{inventory:g} / {monthly:g} * 30 = {days:g} days",
        "assumptions": ["Month is treated as 30 days.", "Inventory and use share one unit."],
    }


def workbench(*, today: date | None = None) -> dict:
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.apps.commodities.models.consumption import Consumption
    from platform_app.apps.commodities.models.mill_profile import MillProfile
    from platform_app.apps.commodities.models.recipe_line import RecipeLine
    from platform_app.apps.commodities.models.supplier import SupplierQuote
    from platform_app.core.models import Series

    today = today or date.today()
    commodities = {c.id: c for c in db.session.execute(Commodity.scoped()).scalars()}
    inflation = []
    investigate = []
    for commodity in commodities.values():
        series = db.session.get(Series, commodity.series_id) if commodity.series_id else None
        row = intelligence_row(commodity, today=today, series=series)
        year = row["changes"].get("1y")
        if year is not None and year >= 8:
            inflation.append({
                "title": f"{commodity.name} is up {year:+.2f}% over 1 year",
                "row": row,
                "assumptions": ["1 year change uses the latest observation versus the point on or before 365 days earlier."],
                "source": row["lineage"]["source_key"],
                "formula": "(latest - prior_1y) / prior_1y * 100",
            })
        if row["unusual"] or row["lineage"]["placeholder"] or row["lineage"]["stale"]:
            investigate.append({
                "title": f"Investigate {commodity.name}",
                "row": row,
                "assumptions": row["unusual_reasons"] or [row["lineage"]["reliability_note"]],
                "source": row["lineage"]["source_key"],
                "formula": "unusual if |1w| >= max(2 * volatility, 5%) or percentile is outside 5 to 95",
            })

    quotes = db.session.execute(SupplierQuote.scoped().order_by(SupplierQuote.quoted_on.desc()).limit(200)).scalars().all()
    diverging = []
    savings = []
    for quote in quotes:
        comparison = compare_quote(quote, commodities.get(quote.commodity_id) if quote.commodity_id else None)
        if comparison["gap_pct"] is None:
            continue
        item = {
            "title": f"{quote.supplier.name}: {comparison['note']}",
            "comparison": comparison,
            "assumptions": comparison["assumptions"],
            "source": f"quote {quote.id} on {quote.quoted_on.isoformat()}",
            "formula": comparison["landed"]["formula"] if comparison["landed"] else "",
        }
        if comparison["gap_pct"] <= -5:
            savings.append(item)
        elif abs(comparison["gap_pct"]) >= 8:
            diverging.append(item)

    upcoming = []
    coverage = []
    for row in db.session.execute(Consumption.scoped()).scalars():
        commodity = commodities.get(row.commodity_id)
        cov = coverage_row(row, commodity)
        if cov is None:
            continue
        coverage.append(cov)
        if cov["coverage_days"] <= (row.purchase_every_days or 21):
            upcoming.append({
                "title": f"{commodity.name if commodity else 'Input'} covers {cov['coverage_days']:g} days",
                "coverage": cov,
                "assumptions": cov["assumptions"],
                "source": "cmd_consumption",
                "formula": cov["formula"],
            })

    lines = db.session.execute(RecipeLine.scoped().order_by(RecipeLine.id).limit(40)).scalars().all()
    priced = []
    for line in lines:
        commodity = line.commodity
        points = series_points(commodity.series_id) if commodity is not None and commodity.series_id else []
        priced.append(_Priced(line, points))
    recipe = recipe_cost(priced, today)
    sensitivity = []
    for shock in (5, 10, -5):
        shocked = shocked_cost(recipe["current"], shock)
        if shocked is None:
            continue
        sensitivity.append({
            "shock_pct": shock,
            "cost": shocked,
            "formula": f"{recipe['current']:g} * (1 + {shock:g}/100)",
            "assumptions": ["Applies the same percent shock to the whole recipe cost.",
                            "Uses stored recipe weights times latest stored prices."],
            "source": "cmd_recipe_lines",
        })

    profile = db.session.execute(MillProfile.scoped()).scalar()
    mill = mill_versus_flour(profile) if profile is not None else None
    return {
        "as_of": today.isoformat(),
        "inflation": inflation,
        "savings": savings,
        "investigate": investigate,
        "diverging": diverging,
        "upcoming": upcoming,
        "coverage": coverage,
        "recipe": recipe,
        "sensitivity": sensitivity,
        "mill": mill,
        "profile": profile,
    }


class _Priced:
    def __init__(self, line, points):
        self.ingredient_name = line.ingredient_name
        self.weight = line.weight
        self.points = points


def per_lb_from_commodity(commodity) -> float | None:
    if commodity is None or not commodity.series_id:
        return None
    points = series_points(commodity.series_id)
    if not points:
        return None
    converted = price_per_unit(points[-1][1], commodity.display_unit or commodity.unit, "lb",
                               commodity=commodity.name)
    return None if converted is None else converted["price"]
