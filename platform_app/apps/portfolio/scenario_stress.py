"""Simple offline scenario stress on seeded allocation (Month 2).

Heuristic only: bond-like holdings (name/symbol contains bond) get a price shock from
rate_change_pct; others get a mild equity shock from inflation_pct. Analysis only, not advice.
"""
from platform_app.apps.portfolio.allocation import holding_allocation


def _is_bond_like(holding) -> bool:
    blob = f"{holding.symbol or ''} {holding.name or ''}".lower()
    return "bond" in blob


def stress_allocation(holdings, scenario) -> dict:
    """Return allocation-like rows with stressed_price / stressed_value / shock_pct."""
    base = holding_allocation(holdings)
    rate = float(scenario.rate_change_pct or 0.0)
    infl = float(scenario.inflation_pct or 0.0)
    # Bond: duration-ish -3% value per +1 rate point; equity: -0.5% per +1 inflation point
    rows = []
    stressed_total = 0.0
    for r in base["rows"]:
        h = r["holding"]
        price = r["price"]
        if price is None:
            rows.append({**r, "shock_pct": None, "stressed_price": None, "stressed_value": None})
            continue
        if _is_bond_like(h):
            shock_pct = -3.0 * rate
        else:
            shock_pct = -0.5 * infl
        stressed_price = price * (1.0 + shock_pct / 100.0)
        stressed_value = float(h.quantity) * stressed_price
        stressed_total += stressed_value
        rows.append({
            **r,
            "shock_pct": round(shock_pct, 2),
            "stressed_price": round(stressed_price, 4),
            "stressed_value": round(stressed_value, 2),
        })
    for r in rows:
        sv = r.get("stressed_value")
        r["stressed_weight"] = (
            round(sv / stressed_total * 100.0, 2) if sv is not None and stressed_total > 0 else None
        )
    return {
        "scenario": scenario,
        "base": base,
        "rows": rows,
        "stressed_total": round(stressed_total, 2),
        "base_total": base["total"],
        "delta": round(stressed_total - (base["total"] or 0.0), 2),
    }
