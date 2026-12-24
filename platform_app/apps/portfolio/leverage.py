"""Read-only leverage and liquidation-risk calculator.

Uses only the numbers the user types. It does not know any exchange maintenance table.
equity = collateral - debt
leverage = collateral / equity when equity > 0
loan-to-value = debt / collateral
price drop to maintenance = 1 - debt / (collateral * (1 - maintenance))
when that expression is defined. A result is a sensitivity check, not a broker quote.
"""
from platform_app.core.numbers import NotFiniteError, parse_finite


def _num(value, field, *, min_value=None):
    try:
        number = parse_finite(value, field=field)
    except NotFiniteError as exc:
        raise ValueError(str(exc)) from exc
    if min_value is not None and number < min_value:
        raise ValueError(f"{field} must be at least {min_value:g}")
    return number


def leverage_snapshot(collateral, debt, maintenance_pct, *, shock_pct=0.0):
    """Current exposure and a shocked collateral value. maintenance_pct is 0 to 100."""
    collateral = _num(collateral, "collateral", min_value=0)
    debt = _num(debt, "debt", min_value=0)
    maintenance_pct = _num(maintenance_pct, "maintenance margin", min_value=0)
    shock_pct = _num(shock_pct, "shock percent")
    if maintenance_pct >= 100:
        raise ValueError("maintenance margin must be below 100")
    equity = collateral - debt
    shocked = collateral * (1.0 + shock_pct / 100.0)
    shocked_equity = shocked - debt
    maint = maintenance_pct / 100.0
    drop = None
    if collateral > 0 and maint < 1:
        floor = debt / (1.0 - maint) if maint < 1 else None
        if floor is not None and collateral > 0:
            drop = 1.0 - floor / collateral
    remaining = None if shocked <= 0 else shocked_equity / shocked
    return {
        "collateral": collateral,
        "debt": debt,
        "equity": equity,
        "leverage": None if equity <= 0 else collateral / equity,
        "ltv": None if collateral <= 0 else debt / collateral,
        "maintenance": maint,
        "drop_to_maintenance": drop,
        "shock_pct": shock_pct,
        "shocked_collateral": shocked,
        "shocked_equity": shocked_equity,
        "shocked_margin": remaining,
        "below_maintenance": remaining is not None and remaining < maint,
        "note": "Uses the maintenance percent you typed. Exchange rules are not verified.",
    }
