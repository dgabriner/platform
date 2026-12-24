"""Landed cost and supplier versus benchmark comparison. Pure helpers plus workspace reads."""
from __future__ import annotations

from platform_app.apps.commodities.intel import series_points
from platform_app.apps.commodities.units import canonical_unit, convert_quantity, price_per_unit
from platform_app.core.numbers import finite


def landed_cost(quote, *, target_unit: str = "lb", commodity_name: str | None = None) -> dict | None:
    """Package price plus freight, normalized to `target_unit` when conversion is documented."""
    qty = finite(getattr(quote, "package_qty", None))
    price = finite(getattr(quote, "package_price", None))
    freight = finite(getattr(quote, "freight", 0.0)) or 0.0
    unit = canonical_unit(getattr(quote, "package_unit", None))
    currency = (getattr(quote, "currency", None) or "USD").upper()
    if qty is None or price is None or qty <= 0 or unit is None:
        return None
    package_total = price + freight
    per_package_unit = package_total / qty
    converted_qty = convert_quantity(qty, unit, target_unit, commodity=commodity_name)
    per_target = None
    comparable_unit = canonical_unit(target_unit)
    formula = (
        f"({price:g} package + {freight:g} freight) / {qty:g} {unit} = {per_package_unit:.6g} {currency}/{unit}"
    )
    assumptions = [f"currency {currency}", "freight is added once to this package"]
    if converted_qty is not None:
        per_target = package_total / converted_qty["quantity"]
        formula += (
            f"; {package_total:g} / {converted_qty['quantity']:.6g} {comparable_unit} = "
            f"{per_target:.6g} {currency}/{comparable_unit}"
        )
        assumptions.extend(converted_qty.get("assumptions") or [])
    elif unit == comparable_unit:
        per_target = per_package_unit
    else:
        # Dozen, gallon, and kWh stay in the package unit unless a documented factor exists.
        per_target = per_package_unit
        comparable_unit = unit
        assumptions.append(
            f"kept {unit}; no documented conversion from {unit} to {canonical_unit(target_unit)}"
        )
    return {
        "package_total": round(package_total, 4),
        "per_package_unit": per_package_unit,
        "package_unit": unit,
        "per_target": per_target,
        "target_unit": comparable_unit,
        "currency": currency,
        "formula": formula,
        "assumptions": assumptions,
        "comparable": currency == "USD" and per_target is not None,
    }


def benchmark_price(commodity, *, target_unit: str = "lb") -> dict | None:
    if commodity is None or not commodity.series_id:
        return None
    points = series_points(commodity.series_id)
    if not points:
        return None
    day, value = points[-1]
    unit = commodity.display_unit or commodity.unit
    converted = price_per_unit(value, unit, target_unit, commodity=commodity.name)
    return {
        "price": value,
        "unit": unit,
        "date": day.isoformat(),
        "per_target": None if converted is None else converted["price"],
        "target_unit": target_unit,
        "formula": None if converted is None else converted["formula"],
        "assumptions": [] if converted is None else converted.get("assumptions") or [],
        "basis": commodity.price_basis or "unknown",
        "name": commodity.name,
    }


def compare_quote(quote, commodity=None, *, target_unit: str = "lb") -> dict:
    commodity = commodity if commodity is not None else getattr(quote, "commodity", None)
    name = commodity.name if commodity is not None else None
    landed = landed_cost(quote, target_unit=target_unit, commodity_name=name)
    compare_unit = landed["target_unit"] if landed and landed.get("target_unit") else target_unit
    bench = benchmark_price(commodity, target_unit=compare_unit) if commodity is not None else None
    gap = None
    gap_pct = None
    note = "No comparison: quote or benchmark could not be normalized to the same unit and currency."
    if landed and landed["comparable"] and bench and bench["per_target"] not in (None, 0):
        gap = landed["per_target"] - bench["per_target"]
        gap_pct = round(gap / bench["per_target"] * 100.0, 2)
        note = (
            f"Landed {landed['per_target']:.4g} USD/{compare_unit} versus benchmark "
            f"{bench['per_target']:.4g} USD/{compare_unit} ({bench['basis']}) on {bench['date']}."
        )
    return {
        "quote": quote,
        "landed": landed,
        "benchmark": bench,
        "gap": gap,
        "gap_pct": gap_pct,
        "note": note,
        "assumptions": (landed or {}).get("assumptions", []) + [
            "Supplier quotes and market benchmarks are different bases.",
            "A saving is not a recommendation to buy.",
        ],
    }


def bulk_savings(small_quote, bulk_quote, monthly_qty, *, target_unit: str = "lb") -> dict | None:
    small = landed_cost(small_quote, target_unit=target_unit)
    bulk = landed_cost(bulk_quote, target_unit=target_unit)
    qty = finite(monthly_qty)
    if not small or not bulk or qty is None or qty <= 0:
        return None
    if small["per_target"] is None or bulk["per_target"] is None:
        return None
    save_per = small["per_target"] - bulk["per_target"]
    return {
        "save_per_unit": save_per,
        "save_month": round(save_per * qty, 2),
        "formula": (
            f"({small['per_target']:.6g} - {bulk['per_target']:.6g}) * {qty:g} {target_unit}/month"
        ),
        "assumptions": [
            "Uses landed cost, including freight.",
            "Ignores storage, cash tied up, and spoilage unless those are added to freight.",
        ],
    }
