"""Account cash from pf_cash_movements. Amounts are stored positive; sign comes from kind.

Deposit 1000, withdrawal 200, interest 5, fee 1 leaves 804. Transfers are two rows:
transfer_out on the source and transfer_in on the destination, same amount and date.
"""
from datetime import date

from platform_app.apps.portfolio.models.book import CASH_IN, CASH_OUT
from platform_app.core.numbers import finite


def signed_cash(kind, amount):
    value = finite(amount)
    if value is None:
        return None
    if kind in CASH_IN:
        return value
    if kind in CASH_OUT:
        return -value
    return None


def cash_balance(movements, as_of: date | None = None, *, currency: str | None = None) -> float:
    """Sum signed cash on or before as_of. Optional currency filter. Missing amounts are skipped."""
    total = 0.0
    for row in movements:
        if as_of is not None and row.date > as_of:
            continue
        if currency and (row.currency or "USD") != currency:
            continue
        signed = signed_cash(row.kind, row.amount)
        if signed is None:
            continue
        total += signed
    return total


def cash_by_account(movements, as_of: date | None = None) -> dict:
    """account_id -> {currency -> balance}."""
    out = {}
    for row in movements:
        if as_of is not None and row.date > as_of:
            continue
        signed = signed_cash(row.kind, row.amount)
        if signed is None:
            continue
        bucket = out.setdefault(row.account_id, {})
        code = row.currency or "USD"
        bucket[code] = bucket.get(code, 0.0) + signed
    return out
