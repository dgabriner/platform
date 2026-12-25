# Real Estate underwriting formulas

Advisory calculations only. Nothing here submits an offer or contacts a person.
Percents are stored as `20` for 20 percent. Money is nominal dollars.

## Loan payment

Standard amortizing payment, same as `deals.monthly_payment`:

```
n = term_years * 12
r = (annual_rate_pct / 100) / 12
payment = principal * r * (1+r)^n / ((1+r)^n - 1)
```

A 0 percent rate uses `principal / n`. Cash purchases have no loan and no payment.

Sample: `$160,000` at `6.5%` for `30` years is `$1,011.31` per month.

## Cash invested

```
down = purchase_price * down_payment_pct / 100
loan = purchase_price - down
cash_invested = down + closing_cost + rehab_cost
```

Cash purchases use `down_payment_pct = 100`. Seller financing and agricultural loans use the same cash-invested formula with their own down payment, rate and term.

## Income and cash flow

```
GSI = rent_monthly * 12
EGI = GSI * (1 - vacancy_pct / 100)
operating = tax_annual + insurance_annual + utilities_monthly * 12
            + opex_monthly * 12 + capex_annual
NOI = EGI - operating
annual_debt_service = monthly_payment * 12
annual_cash_flow = NOI - annual_debt_service
cash_on_cash_pct = annual_cash_flow / cash_invested * 100
DSCR = NOI / annual_debt_service
```

DSCR is omitted when there is no debt service.

## Break-even occupancy

```
break_even_occupancy_pct = (operating + annual_debt_service) / GSI * 100
```

Omitted when GSI is 0.

## Remaining balance and resale

After `hold_years * 12` payments, unpaid principal uses the standard remaining-balance formula. Sale proceeds are `resale_price * (1 - selling_cost_pct / 100)`. If resale price is unset, the purchase price is used and labeled as an assumption.

```
equity_at_sale = sale_proceeds - remaining_balance
profit_after_sale = equity_at_sale + annual_cash_flow * hold_years - cash_invested
```

This ignores tax on sale and principal paydown timing inside each year.

## Purchase-price sensitivity

The same scenario is recomputed at 90, 95, 100, 105 and 110 percent of the purchase price.

## Maximum-offer worksheet

Binary search finds the highest price from `$1` to `3x` the current price that still meets:

- cash-on-cash at least `target_coc_pct` (default 8)
- and, when financed, DSCR at least `target_dscr` (default 1.25)

The worksheet is advisory. A person decides whether to write an offer. The app does not submit offers.

## Defaults (assumptions when a field is unset)

| Financing | Down | Rate | Term |
|---|---|---|---|
| Cash | 100% | n/a | n/a |
| Conventional | 20% | 6.5% | 30 years |
| Seller | 10% | 6.0% | 10 years |
| Agricultural loan | 20% | 6.5% | 30 years |

Other defaults: vacancy 5%, selling cost 6%, hold 5 years, zero for unset cost and income fields.
