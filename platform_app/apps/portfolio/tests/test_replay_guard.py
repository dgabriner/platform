"""C5b (Reviewer follow-up): per-date floor in check_new_trades and a delete guard on the page,
the API and admin. A clean holding never goes below zero shares on any date; legacy-negative data
is never made more negative."""
from datetime import date

from platform_app.apps.portfolio.ledger import check_new_trades, worsens

URL = "/api/v1/portfolio/transactions"


def _t(d, kind, q):
    return {"date": date.fromisoformat(d), "kind": kind, "quantity": q}


def test_reviewer_case_low_earlier_does_not_hide_later_oversell():
    """Stored buy 10, sell 15, buy 20 (positions 10, -5, 15). A new sell of 18 afterwards would end
    at -3. The old overall-low floor (-5) accepted it; per date, -3 is below min(0, 15) = 0."""
    stored = [_t("2025-01-01", "buy", 10), _t("2025-02-01", "sell", 15), _t("2025-03-01", "buy", 20)]
    sell18 = _t("2025-04-01", "sell", 18)
    accepted, rejected = check_new_trades(stored, [sell18])
    assert accepted == [] and rejected == [sell18]
    ok = _t("2025-04-01", "sell", 15)                  # exact exit is fine
    assert check_new_trades(stored, [ok]) == ([ok], [])
    deeper = _t("2025-02-01", "sell", 1)               # -6 on a date already at -5: worse, rejected
    assert check_new_trades(stored, [deeper])[1] == [deeper]


def test_worsens_compares_every_date():
    before = [_t("2025-01-01", "buy", 5)]
    assert worsens(before, before + [_t("2025-01-02", "sell", 6)])
    assert not worsens(before, before + [_t("2025-01-02", "sell", 5)])
    # same-day buy then sell, either order: buys first within a day
    assert not worsens([], [_t("2025-01-03", "sell", 2), _t("2025-01-03", "buy", 2)])
