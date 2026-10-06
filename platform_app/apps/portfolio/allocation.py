"""Portfolio allocation: current value, weights, target weights, rebalance suggestions."""
from platform_app.core.data.summary import latest_value


def holding_allocation(holdings) -> dict:
    """Compute current value, weight, target weight, and buy/sell suggestion per holding.

    Value = latest series price * quantity when a series is linked; otherwise cost_basis *
    quantity when cost_basis is set; otherwise the holding is skipped for totals.
    target_weight is a percent of portfolio (0-100). Rebalance suggestion is the dollar
    amount to buy (positive) or sell (negative) to reach the target weight.
    """
    rows = []
    for h in holdings:
        price = latest_value(h.series_id) if h.series_id else None
        if price is None and h.cost_basis is not None:
            price = float(h.cost_basis)
        value = None if price is None else float(h.quantity) * price
        rows.append({
            "holding": h,
            "price": price,
            "value": value,
            "target_weight": h.target_weight,
        })
    total = sum(r["value"] for r in rows if r["value"] is not None) or 0.0
    pie = []
    for r in rows:
        value = r["value"]
        weight = (value / total * 100.0) if value is not None and total > 0 else None
        target = r["target_weight"]
        suggestion = None
        if target is not None and total > 0 and value is not None:
            target_value = total * (float(target) / 100.0)
            suggestion = round(target_value - value, 2)
        r["weight"] = None if weight is None else round(weight, 2)
        r["suggestion"] = suggestion
        if value is not None and value > 0:
            pie.append({"name": r["holding"].symbol, "value": round(value, 2)})
    return {"rows": rows, "total": round(total, 2), "pie": pie}
