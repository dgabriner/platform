"""C5 Tiingo quota guard: the watchlist and its daily schedule stay inside the free tier
(1,000 requests a day, 50 an hour, 500 unique symbols a month)."""
from platform_app.apps.portfolio import quota
from platform_app.apps.portfolio.import_csv import MAX_IMPORT_ROWS
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.core.connectors.tiingo import TiingoConnector


def test_connector_limits_stay_inside_free_tier():
    c = TiingoConnector({})
    assert c.daily_budget <= quota.FREE_REQUESTS_PER_DAY
    assert c.rate_limit.max_calls * 3600 / c.rate_limit.per_seconds <= quota.FREE_REQUESTS_PER_HOUR
    assert c.estimate_requests(False) == 1 and c.default_refresh_seconds == quota.DAY_SECONDS


def test_largest_importable_portfolio_fits_daily_refresh():
    """The holdings import caps a file at MAX_IMPORT_ROWS symbols. Refreshing that many once a
    day costs MAX_IMPORT_ROWS requests: under 1,000 a day, at most 500 symbols, and it drains
    at the connector's 40 an hour in under 24 hours (500 / 40 = 12.5 h)."""
    c = TiingoConnector({})
    per_hour = int(c.rate_limit.max_calls * 3600 / c.rate_limit.per_seconds)
    daily = quota.requests_per_day(MAX_IMPORT_ROWS, quota.DAY_SECONDS, c.estimate_requests(False))
    assert daily == MAX_IMPORT_ROWS == 500
    assert quota.check_plan(MAX_IMPORT_ROWS, daily, c.daily_budget, per_hour) == []
    # One more symbol than the free tier allows is reported
    assert any("500 a month" in p for p in quota.check_plan(501, 501, c.daily_budget, per_hour))
    # Hourly refreshes of 50 symbols (1,200 a day) break the daily budget
    assert any("budget is 1000" in p
               for p in quota.check_plan(50, quota.requests_per_day(50, 3600), c.daily_budget, per_hour))


def _tiingo_series(db, n, every="1d"):
    from platform_app.core.data.schedules import set_schedule
    from platform_app.core.models import Series
    out = []
    for i in range(n):
        s = Series(source="tiingo", external_id=f"T{i}", title=f"T{i}", units="USD", frequency="Daily")
        db.session.add(s)
        db.session.flush()
        set_schedule(s, every, commit=False)
        out.append(s)
    db.session.commit()
    return out


def test_tiingo_quota_from_store(app, db):
    series = _tiingo_series(db, 3)
    h = Holding(symbol="T0", quantity=1.0, series_id=series[0].id)
    db.session.add(h)
    db.session.commit()
    q = quota.tiingo_quota(h.workspace_id)
    assert q["symbols"] == 3 and q["requests_per_day"] == 3 and q["workspace_linked"] == 1
    assert q["effective_budget"] == 1000 and q["ok"] and q["problems"] == []


def test_tiingo_quota_flags_hourly_schedule_and_budget_override(app, db):
    _tiingo_series(db, 50, every="1h")
    q = quota.tiingo_quota()
    assert q["requests_per_day"] == 1200 and not q["ok"]
    cfg = {**app.config, "CONNECTOR_DAILY_BUDGETS": {"tiingo": 300}}
    assert quota.tiingo_quota(config=cfg)["effective_budget"] == 300


def test_home_shows_quota_and_macro_tiles(client, login, viewer, db):
    from platform_app.core.data.fake_seed import ensure_fake_series
    ensure_fake_series(commit=True)
    _tiingo_series(db, 2)
    login(viewer)
    html = client.get("/portfolio/").get_data(as_text=True)
    assert "data-macro-dashboard" in html and 'data-tiingo-quota="ok"' in html
    assert "<b>2 / 500</b> symbols" in html and "<b>2 / 1000</b> scheduled requests a day" in html
    assert "40 an hour connector limit" in html and "free tier 50 an hour" in html
    assert 'data-series-key="fake:FAKE-CRUDE-DEMO"' in html


def test_home_without_macro_series(client, login, viewer, db):
    login(viewer)
    html = client.get("/portfolio/").get_data(as_text=True)
    assert "data-macro-empty" in html and "No transactions yet" in html
