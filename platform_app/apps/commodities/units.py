"""Documented unit conversion for commodity and supplier prices.

Conversions stay inside one dimension. A dozen, a gallon of milk, and a kWh do not
become pounds unless the caller passes an explicit assumption. Currency is not converted.
"""
from __future__ import annotations

from platform_app.core.numbers import finite

# Exact international avoirdupois pound.
LB_PER_KG = 2.2046226218487757
KG_PER_LB = 0.45359237

# Mass units expressed in pounds.
MASS_LB = {
    "lb": 1.0,
    "lbs": 1.0,
    "pound": 1.0,
    "pounds": 1.0,
    "kg": LB_PER_KG,
    "kilogram": LB_PER_KG,
    "g": LB_PER_KG / 1000.0,
    "mt": LB_PER_KG * 1000.0,
    "tonne": LB_PER_KG * 1000.0,
    "ton": 2000.0,  # US short ton, labeled as such
    "cwt": 100.0,   # US hundredweight
    "oz": 1.0 / 16.0,
}

# Standard US bushel weights. These are conventions, not measured lot weights.
BUSHEL_LB = {
    "wheat": 60.0,
    "soy": 60.0,
    "soybeans": 60.0,
    "corn": 56.0,
    "maize": 56.0,
}

CANONICAL = {
    "lb": "lb", "lbs": "lb", "pound": "lb", "pounds": "lb",
    "kg": "kg", "kilogram": "kg",
    "g": "g",
    "mt": "mt", "tonne": "mt",
    "ton": "ton",
    "cwt": "cwt",
    "oz": "oz",
    "bushel": "bushel", "bu": "bushel",
    "dozen": "dozen", "doz": "dozen",
    "gal": "gal", "gallon": "gal",
    "kwh": "kwh",
    "mmbtu": "mmbtu",
    "bbl": "bbl", "barrel": "bbl",
}


def canonical_unit(unit: str | None) -> str | None:
    if not unit:
        return None
    key = str(unit).strip().lower().replace("usd/", "").replace("$/", "")
    return CANONICAL.get(key, key or None)


def convert_quantity(quantity, from_unit: str, to_unit: str, *, commodity: str | None = None,
                     lb_per_unit: float | None = None) -> dict | None:
    """Convert a quantity. Returns None when the conversion is refused."""
    qty = finite(quantity)
    src = canonical_unit(from_unit)
    dst = canonical_unit(to_unit)
    if qty is None or src is None or dst is None:
        return None
    if src == dst:
        return {"quantity": qty, "unit": dst, "formula": f"{qty:g} {src}"}
    pounds = _to_pounds(qty, src, commodity=commodity, lb_per_unit=lb_per_unit)
    if pounds is None:
        return None
    out = _from_pounds(pounds, dst, commodity=commodity, lb_per_unit=lb_per_unit)
    if out is None:
        return None
    return {
        "quantity": out,
        "unit": dst,
        "formula": f"{qty:g} {src} -> {out:.6g} {dst}",
        "assumptions": _assumptions(src, dst, commodity, lb_per_unit),
    }


def price_per_unit(price, from_unit: str, to_unit: str, *, commodity: str | None = None,
                   lb_per_unit: float | None = None) -> dict | None:
    """Convert a price quoted per `from_unit` into a price per `to_unit`."""
    amount = finite(price)
    if amount is None:
        return None
    # Price per unit moves inverse to quantity: $ per kg = $ per lb * lb per kg.
    one = convert_quantity(1.0, to_unit, from_unit, commodity=commodity, lb_per_unit=lb_per_unit)
    if one is None:
        return None
    converted = amount * one["quantity"]
    return {
        "price": converted,
        "unit": canonical_unit(to_unit),
        "formula": f"{amount:g} per {canonical_unit(from_unit)} = {converted:.6g} per {canonical_unit(to_unit)}",
        "assumptions": one.get("assumptions") or [],
    }


def _to_pounds(qty, unit, *, commodity, lb_per_unit):
    if unit in MASS_LB:
        return qty * MASS_LB[unit]
    if unit == "bushel":
        weight = _bushel_lb(commodity)
        return None if weight is None else qty * weight
    if lb_per_unit is not None:
        assumed = finite(lb_per_unit)
        if assumed is None or assumed <= 0:
            return None
        return qty * assumed
    return None


def _from_pounds(pounds, unit, *, commodity, lb_per_unit):
    if unit in MASS_LB:
        return pounds / MASS_LB[unit]
    if unit == "bushel":
        weight = _bushel_lb(commodity)
        return None if weight is None else pounds / weight
    if lb_per_unit is not None:
        assumed = finite(lb_per_unit)
        if assumed is None or assumed <= 0:
            return None
        return pounds / assumed
    return None


def _bushel_lb(commodity):
    if not commodity:
        return None
    name = commodity.strip().lower()
    for key, weight in BUSHEL_LB.items():
        if key in name:
            return weight
    return None


def _assumptions(src, dst, commodity, lb_per_unit):
    notes = []
    if "bushel" in (src, dst):
        weight = _bushel_lb(commodity)
        if weight:
            notes.append(f"US bushel weight {weight:g} lb for {commodity}")
        else:
            notes.append("bushel conversion needs a named commodity with a standard weight")
    if lb_per_unit is not None:
        notes.append(f"caller assumption: {lb_per_unit:g} lb per source unit")
    if src == "ton" or dst == "ton":
        notes.append("ton means US short ton (2000 lb)")
    if src == "cwt" or dst == "cwt":
        notes.append("cwt means US hundredweight (100 lb)")
    return notes
