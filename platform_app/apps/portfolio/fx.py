"""Historical FX: 1 unit of currency equals usd_per_unit USD.

USD is always 1. A missing rate uses the last stored rate on or before the date.
If none exists, conversion returns None and the caller flags the row.
"""
from bisect import bisect_right
from datetime import date

from platform_app.core.numbers import finite


class FxBook:
    """currency -> sorted dates and USD rates."""

    def __init__(self, points: dict):
        self._points = {}
        for currency, rows in points.items():
            ordered = sorted(rows)
            self._points[currency] = ([d for d, _ in ordered], [r for _, r in ordered])

    def usd_per_unit(self, currency: str | None, on: date):
        code = (currency or "USD").upper()
        if code == "USD":
            return 1.0, "usd"
        pair = self._points.get(code)
        if not pair:
            return None, None
        dates, rates = pair
        i = bisect_right(dates, on)
        if not i:
            return None, None
        return rates[i - 1], "fx"

    def to_usd(self, amount, currency, on: date):
        value = finite(amount)
        if value is None:
            return None, None
        rate, source = self.usd_per_unit(currency, on)
        if rate is None:
            return None, None
        return value * rate, source


def load_fx_book(workspace_id: int) -> FxBook:
    from platform_app.apps.portfolio.models.book import FxRate
    from platform_app.core.extensions import db

    rows = db.session.execute(
        db.select(FxRate.currency, FxRate.date, FxRate.usd_per_unit)
        .where(FxRate.workspace_id == workspace_id)
        .order_by(FxRate.currency, FxRate.date)).all()
    points = {}
    for currency, d, rate in rows:
        parsed = finite(rate)
        if parsed is None:
            continue
        points.setdefault(currency, []).append((d, parsed))
    return FxBook(points)
