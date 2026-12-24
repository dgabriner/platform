"""Net asset value in the portfolio base currency (USD unless a book says otherwise).

Holdings use snapshot quantity times the C5 price rule, converted with the FX book.
Cash uses account cash movements. Missing FX leaves the local amount unconverted and flagged.
"""
from datetime import date

from platform_app.apps.portfolio.cash import cash_by_account
from platform_app.apps.portfolio.fx import FxBook
from platform_app.apps.portfolio.returns import PriceBook
from platform_app.core.numbers import finite

STALE_DAYS = 5


def holding_value_usd(holding, price, fx: FxBook, as_of: date):
    qty = finite(holding.quantity)
    px = finite(price)
    if qty is None or px is None:
        return None, "missing_price"
    local = qty * px
    usd, source = fx.to_usd(local, holding.currency or "USD", as_of)
    if usd is None:
        return None, "missing_fx"
    return usd, source


def book_nav(holdings, price_book: PriceBook, fx: FxBook, movements, as_of: date) -> dict:
    rows = []
    missing_fx = 0
    missing_price = 0
    stale = 0
    holdings_usd = 0.0
    for holding in holdings:
        price, source = price_book.price(holding, as_of)
        usd, fx_source = holding_value_usd(holding, price, fx, as_of)
        flag = None
        if usd is None:
            if fx_source == "missing_fx" or (price is not None and fx.to_usd(1, holding.currency or "USD", as_of)[0] is None):
                missing_fx += 1
                flag = "missing_fx"
            else:
                missing_price += 1
                flag = "missing_price"
        else:
            holdings_usd += usd
        rows.append({
            "holding": holding,
            "price": price,
            "price_source": source,
            "value_usd": None if usd is None else round(usd, 2),
            "flag": flag,
        })
    cash_usd = 0.0
    cash_rows = []
    for account_id, by_ccy in cash_by_account(movements, as_of).items():
        for currency, amount in by_ccy.items():
            usd, _source = fx.to_usd(amount, currency, as_of)
            if usd is None:
                missing_fx += 1
                cash_rows.append({"account_id": account_id, "currency": currency,
                                  "amount": amount, "value_usd": None, "flag": "missing_fx"})
                continue
            cash_usd += usd
            cash_rows.append({"account_id": account_id, "currency": currency,
                              "amount": round(amount, 2), "value_usd": round(usd, 2), "flag": None})
    return {
        "as_of": as_of,
        "holdings_usd": round(holdings_usd, 2),
        "cash_usd": round(cash_usd, 2),
        "nav": round(holdings_usd + cash_usd, 2),
        "rows": rows,
        "cash_rows": cash_rows,
        "missing_fx": missing_fx,
        "missing_price": missing_price,
        "stale": stale,
    }
