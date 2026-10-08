"""Tiingo free-tier quota guard for the portfolio watchlist (C5). Reads the database only.

Tiingo's free Starter plan allows 1,000 requests a day, 50 an hour and 500 unique symbols a
month (https://www.tiingo.com/pricing; the same figures are in core/connectors/tiingo.py). The
watchlist here is every series with source "tiingo" (series are global, so all workspaces share
it). A daily refresh costs one request per symbol (Connector.estimate_requests without metadata),
and the shared rate limit (TiingoConnector.rate_limit, 40 an hour) spreads the refreshes out.

The guard reports whether the scheduled refreshes fit the effective daily budget (the
connector's budget, CONNECTOR_DAILY_BUDGETS override included, never above the free 1,000) and
whether the symbol count fits 500 a month. tests/test_tiingo_quota.py checks that the largest
portfolio the holdings import allows (MAX_IMPORT_ROWS symbols, refreshed daily) fits too.
"""
import math

from platform_app.core.extensions import db

FREE_REQUESTS_PER_DAY = 1000
FREE_REQUESTS_PER_HOUR = 50
FREE_UNIQUE_SYMBOLS_PER_MONTH = 500
DAY_SECONDS = 86400


def requests_per_day(symbols: int, interval_seconds: int = DAY_SECONDS, per_refresh: int = 1) -> int:
    """Requests a day for `symbols` series refreshed every `interval_seconds`."""
    return symbols * math.ceil(DAY_SECONDS / interval_seconds) * per_refresh


def check_plan(symbols: int, daily_requests: int, daily_budget: int | None, rate_per_hour: int) -> list[str]:
    """Reasons the plan breaks the free tier (empty list: it fits)."""
    budget = FREE_REQUESTS_PER_DAY if daily_budget is None else min(daily_budget, FREE_REQUESTS_PER_DAY)
    problems = []
    if daily_requests > budget:
        problems.append(f"scheduled refreshes need {daily_requests} requests a day; budget is {budget}")
    if symbols > FREE_UNIQUE_SYMBOLS_PER_MONTH:
        problems.append(f"{symbols} Tiingo symbols; the free tier allows {FREE_UNIQUE_SYMBOLS_PER_MONTH} a month")
    if rate_per_hour and daily_requests > rate_per_hour * 24:
        problems.append(f"{daily_requests} requests cannot drain in a day at {rate_per_hour} an hour")
    return problems


def tiingo_quota(workspace_id: int | None = None, config: dict | None = None) -> dict:
    """Watchlist size, scheduled requests a day, budget use today and whether it all fits."""
    from platform_app.apps.portfolio.models.holding import Holding
    from platform_app.core.connectors.budget import used_today
    from platform_app.core.connectors.registry import get_connector
    from platform_app.core.models import Series, SeriesSchedule

    connector = get_connector("tiingo", config)
    series = db.session.execute(db.select(Series.id, Series.external_id).where(Series.source == "tiingo")).all()
    ids = [s.id for s in series]
    per_refresh = connector.estimate_requests(False)
    daily = 0
    if ids:
        for (interval,) in db.session.execute(
                db.select(SeriesSchedule.interval_seconds)
                .where(SeriesSchedule.series_id.in_(ids), SeriesSchedule.enabled.is_(True))).all():
            daily += requests_per_day(1, interval, per_refresh)
    symbols = len({s.external_id for s in series})
    rate = connector.rate_limit
    rate_per_hour = int(rate.max_calls * 3600 / rate.per_seconds) if rate else 0
    budget = connector.budget_limit
    linked = 0
    if workspace_id is not None and ids:
        linked = db.session.execute(
            db.select(db.func.count(Holding.id))
            .where(Holding.workspace_id == workspace_id, Holding.series_id.in_(ids))).scalar() or 0
    problems = check_plan(symbols, daily, budget, rate_per_hour)
    return {
        "symbols": symbols,
        "symbol_limit": FREE_UNIQUE_SYMBOLS_PER_MONTH,
        "requests_per_day": daily,
        "daily_budget": budget,
        "effective_budget": FREE_REQUESTS_PER_DAY if budget is None else min(budget, FREE_REQUESTS_PER_DAY),
        "rate_per_hour": rate_per_hour,
        "hourly_limit": FREE_REQUESTS_PER_HOUR,
        "used_today": used_today("tiingo"),
        "workspace_linked": linked,
        "configured": connector.is_configured(),
        "ok": not problems,
        "problems": problems,
    }
