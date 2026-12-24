"""Deal underwriting laboratory. Pure calculations; nothing is offered or sent.

All money figures are nominal dollars. Percents are stored as 20 for 20 percent.
See docs/realestate-underwriting.md for the formulas and a hand-worked sample.

Defaults used only when a field is unset (labeled assumptions on the worksheet):
cash purchase: 0 down loan; conventional and ag loan: 20 percent down, 6.5 percent,
30 years; seller financing: 10 percent down, 6.0 percent, 10 years; vacancy 5 percent;
selling cost 6 percent; hold 5 years; target cash-on-cash 8 percent; target DSCR 1.25.
"""
from platform_app.apps.realestate.deals import monthly_payment
from platform_app.apps.realestate.pipeline import FINANCING_KINDS

DEFAULTS = {
    "cash": {"down_payment_pct": 100.0, "loan_rate_pct": 0.0, "loan_term_years": 0},
    "conventional": {"down_payment_pct": 20.0, "loan_rate_pct": 6.5, "loan_term_years": 30},
    "seller": {"down_payment_pct": 10.0, "loan_rate_pct": 6.0, "loan_term_years": 10},
    "ag_loan": {"down_payment_pct": 20.0, "loan_rate_pct": 6.5, "loan_term_years": 30},
}

ASSUMED = {
    "vacancy_pct": 5.0,
    "selling_cost_pct": 6.0,
    "hold_years": 5,
    "target_coc_pct": 8.0,
    "target_dscr": 1.25,
    "closing_cost": 0.0,
    "rehab_cost": 0.0,
    "tax_annual": 0.0,
    "insurance_annual": 0.0,
    "utilities_monthly": 0.0,
    "opex_monthly": 0.0,
    "rent_monthly": 0.0,
    "capex_annual": 0.0,
}


def _num(value, default=0.0):
    return default if value is None else value


def remaining_balance(principal: float, annual_rate_pct: float, term_years: int, months_paid: int) -> float:
    """Unpaid principal after `months_paid` amortizing payments. Cash loans return 0."""
    if principal is None or principal <= 0 or not term_years or term_years <= 0:
        return 0.0
    n = int(term_years) * 12
    paid = max(0, min(int(months_paid), n))
    if paid >= n:
        return 0.0
    if annual_rate_pct is None or annual_rate_pct == 0:
        return round(principal * (n - paid) / n, 2)
    r = (annual_rate_pct / 100.0) / 12.0
    growth = (1 + r) ** n
    paid_growth = (1 + r) ** paid
    balance = principal * (growth - paid_growth) / (growth - 1)
    return round(balance, 2)


def scenario_inputs(raw: dict | None = None, *, price: float | None = None) -> dict:
    """Fill defaults. `raw` values that are set win. Purchase price falls back to `price`."""
    raw = dict(raw or {})
    kind = raw.get("financing_kind") or "conventional"
    if kind not in FINANCING_KINDS:
        raise ValueError("invalid financing kind")
    filled = {"financing_kind": kind, "name": raw.get("name") or "Scenario"}
    for key, default in DEFAULTS[kind].items():
        filled[key] = default if raw.get(key) is None else raw[key]
    for key, default in ASSUMED.items():
        filled[key] = default if raw.get(key) is None else raw[key]
    filled["purchase_price"] = raw.get("purchase_price") if raw.get("purchase_price") is not None else price
    filled["resale_price"] = raw.get("resale_price")
    filled["notes"] = raw.get("notes")
    return filled


def run_scenario(raw: dict | None = None, *, price: float | None = None) -> dict:
    """Full underwriting result for one scenario. Missing price returns incomplete=True."""
    inp = scenario_inputs(raw, price=price)
    purchase = inp["purchase_price"]
    kind = inp["financing_kind"]
    out = {"inputs": inp, "incomplete": purchase is None or purchase <= 0, "financing_kind": kind}
    if out["incomplete"]:
        return out

    down_pct = 100.0 if kind == "cash" else float(inp["down_payment_pct"])  # finite-ok: stored percent or default
    rate = 0.0 if kind == "cash" else float(inp["loan_rate_pct"])  # finite-ok: stored rate or default
    term = 0 if kind == "cash" else int(inp["loan_term_years"])
    down = round(purchase * down_pct / 100.0, 2)
    loan = round(purchase - down, 2)
    closing = float(_num(inp["closing_cost"]))  # finite-ok: stored cost or default 0
    rehab = float(_num(inp["rehab_cost"]))  # finite-ok: stored cost or default 0
    cash_invested = round(down + closing + rehab, 2)

    payment = None
    annual_debt = 0.0
    if loan > 0 and term > 0:
        payment = monthly_payment(loan, rate, term)
        annual_debt = round((payment or 0.0) * 12.0, 2)

    rent = float(_num(inp["rent_monthly"]))  # finite-ok: stored rent or default 0
    vacancy = float(_num(inp["vacancy_pct"], 5.0))  # finite-ok: stored vacancy or default 5
    gsi = round(rent * 12.0, 2)
    egi = round(gsi * (1.0 - vacancy / 100.0), 2)
    tax = float(_num(inp["tax_annual"]))  # finite-ok: stored tax or default 0
    insurance = float(_num(inp["insurance_annual"]))  # finite-ok: stored insurance or default 0
    utilities = round(float(_num(inp["utilities_monthly"])) * 12.0, 2)  # finite-ok: stored utilities or 0
    opex = round(float(_num(inp["opex_monthly"])) * 12.0, 2)  # finite-ok: stored opex or 0
    capex = float(_num(inp["capex_annual"]))  # finite-ok: stored capex or default 0
    operating = round(tax + insurance + utilities + opex + capex, 2)
    noi = round(egi - operating, 2)
    annual_cf = round(noi - annual_debt, 2)
    coc = None if cash_invested <= 0 else round(annual_cf / cash_invested * 100.0, 2)
    dscr = None if annual_debt <= 0 else round(noi / annual_debt, 3)

    # Break-even occupancy: rent needed so NOI covers debt service, as a percent of GSI.
    break_even_occ = None
    if gsi > 0:
        needed_egi = operating + annual_debt
        break_even_occ = round(needed_egi / gsi * 100.0, 2)

    hold = int(inp["hold_years"] or 5)
    resale = inp["resale_price"] if inp["resale_price"] is not None else purchase
    sell_pct = float(_num(inp["selling_cost_pct"], 6.0))  # finite-ok: stored selling cost or default 6
    sale_proceeds = round(float(resale) * (1.0 - sell_pct / 100.0), 2)  # finite-ok: resale is stored or purchase
    remain = remaining_balance(loan, rate, term, hold * 12) if loan > 0 else 0.0
    equity_at_sale = round(sale_proceeds - remain, 2)
    total_cf = round(annual_cf * hold, 2)
    profit = round(equity_at_sale + total_cf - cash_invested, 2)

    out.update({
        "down_payment": down,
        "loan_amount": loan,
        "monthly_payment": payment,
        "annual_debt_service": annual_debt,
        "cash_invested": cash_invested,
        "gross_scheduled_income": gsi,
        "effective_gross_income": egi,
        "operating_expenses": operating,
        "noi": noi,
        "annual_cash_flow": annual_cf,
        "cash_on_cash_pct": coc,
        "dscr": dscr,
        "break_even_occupancy_pct": break_even_occ,
        "hold_years": hold,
        "resale_price": float(resale),  # finite-ok: stored resale or purchase price
        "sale_proceeds": sale_proceeds,
        "remaining_balance": remain,
        "equity_at_sale": equity_at_sale,
        "profit_after_sale": profit,
        "sensitivity": price_sensitivity(inp),
        "max_offer": max_offer_worksheet(inp),
    })
    return out


def price_sensitivity(inp: dict) -> list[dict]:
    """Recompute cash-on-cash and DSCR at 90 to 110 percent of the purchase price."""
    price = inp.get("purchase_price")
    if price is None or price <= 0:
        return []
    rows = []
    for pct in (90, 95, 100, 105, 110):
        trial = dict(inp)
        trial["purchase_price"] = round(price * pct / 100.0, 2)
        if trial.get("resale_price") is None:
            trial["resale_price"] = trial["purchase_price"]
        result = _metrics_only(trial)
        rows.append({"price_pct": pct, "purchase_price": trial["purchase_price"], **result})
    return rows


def _metrics_only(inp: dict) -> dict:
    """Cash flow metrics without nested sensitivity or max-offer (avoids recursion)."""
    purchase = inp["purchase_price"]
    kind = inp["financing_kind"]
    down_pct = 100.0 if kind == "cash" else float(inp["down_payment_pct"])  # finite-ok: stored percent
    rate = 0.0 if kind == "cash" else float(inp["loan_rate_pct"])  # finite-ok: stored rate
    term = 0 if kind == "cash" else int(inp["loan_term_years"])
    down = purchase * down_pct / 100.0
    loan = purchase - down
    cash_invested = down + float(_num(inp["closing_cost"])) + float(_num(inp["rehab_cost"]))  # finite-ok: stored costs
    payment = monthly_payment(loan, rate, term) if loan > 0 and term > 0 else None
    annual_debt = (payment or 0.0) * 12.0
    rent = float(_num(inp["rent_monthly"]))  # finite-ok: stored rent
    vacancy = float(_num(inp["vacancy_pct"], 5.0))  # finite-ok: stored vacancy
    egi = rent * 12.0 * (1.0 - vacancy / 100.0)
    operating = (float(_num(inp["tax_annual"])) + float(_num(inp["insurance_annual"]))  # finite-ok: stored costs
                 + float(_num(inp["utilities_monthly"])) * 12.0 + float(_num(inp["opex_monthly"])) * 12.0  # finite-ok: stored monthly costs
                 + float(_num(inp["capex_annual"])))  # finite-ok: stored capex
    noi = egi - operating
    annual_cf = noi - annual_debt
    coc = None if cash_invested <= 0 else annual_cf / cash_invested * 100.0
    dscr = None if annual_debt <= 0 else noi / annual_debt
    return {
        "cash_on_cash_pct": None if coc is None else round(coc, 2),
        "dscr": None if dscr is None else round(dscr, 3),
        "annual_cash_flow": round(annual_cf, 2),
        "monthly_payment": payment,
    }


def max_offer_worksheet(inp: dict) -> dict:
    """Highest purchase price that still meets the target cash-on-cash and, when financed,
    the target DSCR. Binary search, 40 steps, from $1 to 3x the current price (or $1).
    Advisory only: a person decides the offer."""
    price = inp.get("purchase_price") or 0.0
    hi = max(price * 3.0, 1.0)
    target_coc = float(_num(inp.get("target_coc_pct"), 8.0))  # finite-ok: stored target or default 8
    target_dscr = float(_num(inp.get("target_dscr"), 1.25))  # finite-ok: stored target or default 1.25
    financed = inp.get("financing_kind") != "cash"

    def meets(trial_price: float) -> bool:
        trial = dict(inp)
        trial["purchase_price"] = trial_price
        m = _metrics_only(trial)
        if m["cash_on_cash_pct"] is None or m["cash_on_cash_pct"] < target_coc:
            return False
        if financed and m["dscr"] is not None and m["dscr"] < target_dscr:
            return False
        return True

    lo, best = 1.0, None
    if meets(lo):
        best = lo
        for _ in range(40):
            mid = (lo + hi) / 2.0
            if meets(mid):
                best = mid
                lo = mid
            else:
                hi = mid
    suggested = None if best is None else round(best, 2)
    at_suggested = None
    if suggested is not None:
        trial = dict(inp)
        trial["purchase_price"] = suggested
        at_suggested = _metrics_only(trial)
    return {
        "target_coc_pct": target_coc,
        "target_dscr": target_dscr,
        "suggested_max_offer": suggested,
        "metrics_at_suggested": at_suggested,
        "note": "Advisory worksheet from the stated assumptions. No offer is submitted.",
    }


def scenario_from_model(row) -> dict:
    """Dict of stored scenario fields for run_scenario."""
    keys = (
        "name", "financing_kind", "purchase_price", "down_payment_pct", "loan_rate_pct",
        "loan_term_years", "closing_cost", "rehab_cost", "tax_annual", "insurance_annual",
        "utilities_monthly", "opex_monthly", "rent_monthly", "vacancy_pct", "capex_annual",
        "hold_years", "resale_price", "selling_cost_pct", "target_coc_pct", "target_dscr", "notes",
    )
    return {k: getattr(row, k) for k in keys}
