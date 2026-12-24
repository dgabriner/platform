"""Historical scenario replay from stored prices. No network.

When every priced holding has observations on both start and end, the replay applies
the realized price change. Holdings without both prices are listed as incomplete.
"""
from datetime import date

from platform_app.apps.portfolio.returns import PriceBook
from platform_app.core.numbers import finite


def replay_window(holdings, book: PriceBook, start: date, end: date) -> dict:
    rows = []
    base_total = 0.0
    end_total = 0.0
    incomplete = 0
    for holding in holdings:
        qty = finite(holding.quantity) or 0.0
        p0, s0 = book.price(holding, start)
        p1, s1 = book.price(holding, end)
        if p0 is None or p1 is None or s0 != "series" or s1 != "series":
            incomplete += 1
            rows.append({"holding": holding, "start_price": p0, "end_price": p1,
                         "change_pct": None, "base_value": None, "end_value": None,
                         "incomplete": True})
            continue
        base = qty * p0
        finish = qty * p1
        base_total += base
        end_total += finish
        rows.append({
            "holding": holding, "start_price": p0, "end_price": p1,
            "change_pct": None if p0 == 0 else (p1 / p0 - 1.0) * 100.0,
            "base_value": round(base, 2), "end_value": round(finish, 2),
            "incomplete": False,
        })
    return {
        "start": start, "end": end, "rows": rows,
        "base_total": round(base_total, 2), "end_total": round(end_total, 2),
        "delta": round(end_total - base_total, 2),
        "incomplete": incomplete,
        "ready": incomplete == 0 and bool(rows),
    }
