"""Portfolio allocation: current value, weights, target weights, rebalance suggestions.

Prices: the latest observation of the linked series. A holding with no linked series (or a
series with no observations yet) falls back to its cost basis, and the row says so with
price_source="cost_basis"; the result also reports how much of the total value is cost based.

Rebalance: entered targets need not add up to 100. They are normalized (scaled so they add up
to 100) across the holdings that have both a target and a value, and that group's current value
is redistributed by those weights. So buys and sells always net to zero, to the cent. Holdings
without a target are left as they are.
"""
from platform_app.core.data.summary import latest_value
from platform_app.core.numbers import finite

TARGET_SUM_TOLERANCE = 0.01   # percentage points

COST_BASIS_NO_SERIES = "cost basis, no price series"
COST_BASIS_NO_DATA = "cost basis, series has no price yet"


def _price(h):
    """(price, price_source, price_note) for one holding."""
    if h.series_id:
        price = latest_value(h.series_id)
        if price is not None:
            return float(price), "series", None
    if h.cost_basis is not None:
        return float(h.cost_basis), "cost_basis", COST_BASIS_NO_DATA if h.series_id else COST_BASIS_NO_SERIES
    return None, None, None


def _rebalance(rows) -> dict:
    """Fill normalized_target and suggestion on the rows that take part; returns a summary."""
    pool = [r for r in rows if r["target_weight"] is not None and r["value"] is not None]
    pool_value = sum(r["value"] for r in pool)
    pool_target = sum(float(r["target_weight"]) for r in pool)
    if not pool or pool_target <= 0 or pool_value <= 0:
        return {"pool_value": round(pool_value, 2), "pool_target": round(pool_target, 2), "applied": False}
    cents = {}
    for r in pool:
        share = float(r["target_weight"]) / pool_target
        r["normalized_target"] = round(share * 100.0, 2)
        cents[id(r)] = round((pool_value * share - r["value"]) * 100)
    residual = sum(cents.values())   # rounding leftovers: give them to the largest trade
    if residual:
        biggest = max(pool, key=lambda r: abs(cents[id(r)]))
        cents[id(biggest)] -= residual
    for r in pool:
        r["suggestion"] = cents[id(r)] / 100.0
    return {"pool_value": round(pool_value, 2), "pool_target": round(pool_target, 2), "applied": True}


def holding_allocation(holdings) -> dict:
    """Value, weight, target, normalized target and buy (+) / sell (-) suggestion per holding.

    Returns rows plus: total, pie, cost_basis_value / cost_basis_pct / cost_basis_count (the
    part of total valued at cost basis), target_sum (entered targets), targets_ok (they add up
    to 100, None when no targets), normalized (suggestions scaled the targets), net_suggestion
    (always 0.0 when suggestions exist) and targets_without_value (targets left out because the
    holding has neither a price nor a cost basis).
    """
    rows = []
    for h in holdings:
        price, source, note = _price(h)
        rows.append({
            "holding": h,
            "price": price,
            "price_source": source,
            "price_note": note,
            "value": None if price is None else float(h.quantity) * price,
            "target_weight": h.target_weight,
            "normalized_target": None,
            "suggestion": None,
        })
    total = sum(r["value"] for r in rows if r["value"] is not None) or 0.0
    pie = []
    for r in rows:
        value = r["value"]
        r["weight"] = round(value / total * 100.0, 2) if value is not None and total > 0 else None
        if value is not None and value > 0:
            pie.append({"name": r["holding"].symbol, "value": round(value, 2)})

    cost_value = sum(r["value"] for r in rows if r["price_source"] == "cost_basis" and r["value"] is not None)
    targets = [float(r["target_weight"]) for r in rows if r["target_weight"] is not None]
    target_sum = round(sum(targets), 2)
    rebalance = _rebalance(rows)
    suggestions = [r["suggestion"] for r in rows if r["suggestion"] is not None]
    return {
        "rows": rows,
        "total": round(total, 2),
        "pie": pie,
        "cost_basis_value": round(cost_value, 2),
        "cost_basis_pct": round(cost_value / total * 100.0, 1) if total > 0 else None,
        "cost_basis_count": sum(1 for r in rows if r["price_source"] == "cost_basis"),
        "target_sum": target_sum,
        "targets_ok": None if not targets else abs(target_sum - 100.0) <= TARGET_SUM_TOLERANCE,
        "normalized": rebalance["applied"] and abs(rebalance["pool_target"] - 100.0) > TARGET_SUM_TOLERANCE,
        "rebalance_applied": rebalance["applied"],
        "rebalance_pool_value": rebalance["pool_value"],
        "net_suggestion": round(sum(suggestions), 2) + 0.0 if suggestions else None,
        "targets_without_value": sum(1 for r in rows if r["target_weight"] is not None and r["value"] is None),
    }


def convert_allocation_usd(allocation, fx, as_of) -> dict:
    """Rewrite row values into USD using the FX book. Missing FX leaves the row unconverted."""
    rows = allocation["rows"]
    for row in rows:
        holding = row["holding"]
        value = row.get("value")
        if value is None:
            continue
        usd, source = fx.to_usd(value, getattr(holding, "currency", None) or "USD", as_of)
        row["value_local"] = value
        row["fx_source"] = source
        if usd is None:
            row["fx_missing"] = True
            continue
        row["value"] = usd
        row["fx_missing"] = False
    total = sum(r["value"] for r in rows if r["value"] is not None and not r.get("fx_missing")) or 0.0
    pie = []
    for row in rows:
        value = row["value"]
        row["weight"] = round(value / total * 100.0, 2) if value is not None and total > 0 and not row.get("fx_missing") else None
        if value is not None and value > 0 and not row.get("fx_missing"):
            pie.append({"name": row["holding"].symbol, "value": round(value, 2)})
    allocation["total"] = round(total, 2)
    allocation["pie"] = pie
    allocation["fx_missing_count"] = sum(1 for r in rows if r.get("fx_missing"))
    return allocation


def allocation_groups(rows, attr) -> dict:
    """Group allocation rows by a holding label (asset_class or thesis_label).

    Blank labels become "unclassified". Non-finite values are left out.
    """
    buckets = {}
    for row in rows:
        value = finite(row.get("value"))
        if value is None:
            continue
        label = getattr(row["holding"], attr, None)
        label = str(label).strip() if label else ""
        label = label or "unclassified"
        buckets[label] = buckets.get(label, 0.0) + value
    total = sum(buckets.values())
    grouped = []
    for name, value in sorted(buckets.items(), key=lambda item: (-item[1], item[0])):
        grouped.append({
            "name": name,
            "value": round(value, 2),
            "weight": round(value / total * 100.0, 2) if total > 0 else None,
        })
    return {
        "rows": grouped,
        "total": round(total, 2),
        "pie": [{"name": row["name"], "value": row["value"]} for row in grouped if row["value"] > 0],
    }
