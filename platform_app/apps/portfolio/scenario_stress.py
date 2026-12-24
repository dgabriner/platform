"""Simple offline scenario stress on seeded allocation (Month 2).

Heuristic only when no shock matches a holding: bond-like holdings (name or symbol
contains bond, or asset class is bond) get a price shock from rate_change_pct;
others get a mild equity shock from inflation_pct.

A scenario can also carry explicit shocks (oil +30, rates +1). A matching shock
replaces the heuristic for that holding. Rates shocks move bond prices about
3 percent the other way per point. Other factors pass the percent through.
Several matches are added together. Analysis only, not advice.
"""
from platform_app.apps.portfolio.allocation import holding_allocation
from platform_app.core.numbers import finite

_ALIASES = {
    "oil": "oil",
    "oil_energy": "oil",
    "crude": "oil",
    "energy": "oil",
    "rates": "rates",
    "rate": "rates",
    "bond": "rates",
    "bonds": "rates",
    "inflation": "inflation",
    "cpi": "inflation",
    "recession": "equity",
    "equity": "equity",
    "stocks": "equity",
    "crypto": "crypto",
    "bitcoin": "crypto",
    "fx": "fx",
    "usd": "fx",
    "currency": "fx",
    "gold": "gold",
    "correlation": "correlation",
}


def thesis_key(label):
    """Canonical key for a thesis label or factor. None when blank."""
    if label is None:
        return None
    key = str(label).strip().lower().replace("-", "_").replace(" ", "_")
    if not key:
        return None
    return _ALIASES.get(key, key)


def _is_bond_like(holding) -> bool:
    if (getattr(holding, "asset_class", None) or "").lower() == "bond":
        return True
    blob = f"{holding.symbol or ''} {holding.name or ''}".lower()
    return "bond" in blob


def shock_for_holding(holding, shocks):
    """Sum of matching shock percents, or None when nothing matches.

    Rates on a bond-like holding, or a thesis key shared with the factor or the
    shock's thesis label, counts as a match. A rates match is -3 times the
    point move. Any other factor passes change_pct through.
    """
    if not shocks:
        return None
    holding_key = thesis_key(getattr(holding, "thesis_label", None))
    bond = _is_bond_like(holding)
    total = None
    for shock in shocks:
        factor_key = thesis_key(getattr(shock, "factor", None))
        label_key = thesis_key(getattr(shock, "thesis_label", None))
        matched = False
        if holding_key and (holding_key == factor_key or (label_key and holding_key == label_key)):
            matched = True
        asset = (getattr(holding, "asset_class", None) or "").lower()
        if factor_key == "rates" and bond:
            matched = True
        if factor_key == "crypto" and asset == "crypto":
            matched = True
        if factor_key == "equity" and asset in ("equity", "etf"):
            matched = True
        if factor_key == "gold" and ("gold" in (holding.symbol or "").lower()
                                     or (holding.thesis_label or "").lower() == "gold"):
            matched = True
        if factor_key == "fx" and (holding.currency or "USD") != "USD":
            matched = True
        if not matched:
            continue
        change = finite(getattr(shock, "change_pct", None))
        if change is None:
            continue
        percent = -3.0 * change if factor_key == "rates" else change
        total = percent if total is None else total + percent
    return total


def stress_allocation(holdings, scenario, shocks=None) -> dict:
    """Return allocation-like rows with stressed_price / stressed_value / shock_pct."""
    if shocks is None:
        shocks = list(getattr(scenario, "shocks", None) or [])
    base = holding_allocation(holdings)
    rate = finite(getattr(scenario, "rate_change_pct", None)) or 0.0
    infl = finite(getattr(scenario, "inflation_pct", None)) or 0.0
    rows = []
    stressed_total = 0.0
    for row in base["rows"]:
        holding = row["holding"]
        price = finite(row["price"])
        quantity = finite(getattr(holding, "quantity", None))
        if price is None or quantity is None:
            rows.append({**row, "shock_pct": None, "stressed_price": None, "stressed_value": None})
            continue
        matched = shock_for_holding(holding, shocks)
        if matched is not None:
            shock_pct = matched
        elif _is_bond_like(holding):
            shock_pct = -3.0 * rate
        else:
            shock_pct = -0.5 * infl
        stressed_price = price * (1.0 + shock_pct / 100.0)
        stressed_value = quantity * stressed_price
        stressed_total += stressed_value
        rows.append({
            **row,
            "shock_pct": round(shock_pct, 2),
            "stressed_price": round(stressed_price, 4),
            "stressed_value": round(stressed_value, 2),
        })
    for row in rows:
        stressed_value = row.get("stressed_value")
        row["stressed_weight"] = (
            round(stressed_value / stressed_total * 100.0, 2)
            if stressed_value is not None and stressed_total > 0 else None
        )
    return {
        "scenario": scenario,
        "base": base,
        "rows": rows,
        "stressed_total": round(stressed_total, 2),
        "base_total": base["total"],
        "delta": round(stressed_total - (base["total"] or 0.0), 2),
        "shocks": shocks,
    }
