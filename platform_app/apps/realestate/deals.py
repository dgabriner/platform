"""Deal calculator: price per acre, estimated monthly payment, shortlist median compare."""
from statistics import median


def monthly_payment(principal: float, annual_rate_pct: float, term_years: int) -> float | None:
    """Standard amortizing mortgage payment, or None if inputs are incomplete/invalid."""
    if principal is None or principal <= 0 or term_years is None or term_years <= 0:
        return None
    if annual_rate_pct is None or annual_rate_pct < 0:
        return None
    n = int(term_years) * 12
    if annual_rate_pct == 0:
        return round(principal / n, 2)
    r = (annual_rate_pct / 100.0) / 12.0
    payment = principal * (r * (1 + r) ** n) / ((1 + r) ** n - 1)
    return round(payment, 2)


def deal_row(prop, *, median_ppa: float | None) -> dict:
    """One property's deal metrics. Uses defaults when loan fields are unset (20%, 6.5%, 30y)."""
    ppa = prop.price_per_acre
    down_pct = prop.down_payment_pct if prop.down_payment_pct is not None else 20.0
    rate = prop.loan_rate_pct if prop.loan_rate_pct is not None else 6.5
    term = prop.loan_term_years if prop.loan_term_years is not None else 30
    loan = None
    payment = None
    if prop.price is not None and prop.price > 0:
        loan = prop.price * (1.0 - float(down_pct) / 100.0)  # finite-ok: down_payment_pct column or default 20.0
        payment = monthly_payment(loan, float(rate), int(term))  # finite-ok: loan_rate_pct column or default 6.5
    vs_median = None
    if ppa is not None and median_ppa is not None and median_ppa > 0:
        vs_median = round((ppa - median_ppa) / median_ppa * 100.0, 2)
    return {
        "property": prop,
        "price_per_acre": ppa,
        "down_payment_pct": down_pct,
        "loan_rate_pct": rate,
        "loan_term_years": term,
        "loan_amount": None if loan is None else round(loan, 2),
        "monthly_payment": payment,
        "vs_median_pct": vs_median,
    }


def shortlist_deals(properties) -> dict:
    """Deal rows for the shortlist, sorted by best value (lowest price per acre first).

    Shortlist = status in (new, watching, visited). Passed listings are excluded from the
    median and the sorted deal table.
    """
    from platform_app.apps.realestate.pipeline import on_shortlist
    active = [p for p in properties if on_shortlist(p.status)]
    ppas = [p.price_per_acre for p in active if p.price_per_acre is not None]
    med = median(ppas) if ppas else None
    rows = [deal_row(p, median_ppa=med) for p in active]
    rows.sort(key=lambda r: (r["price_per_acre"] is None, r["price_per_acre"] or 0))
    return {"rows": rows, "median_ppa": med, "count": len(rows)}
