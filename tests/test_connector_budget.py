"""Per-connector daily request budget: defaults, config override, persisted and shared through
the database, refused before any request goes out, and ingest runs end as budget_exhausted.
All offline (FakeTransport)."""
import threading
from datetime import date

import pytest

from platform_app import create_app
from platform_app.core.config import parse_daily_budgets
from platform_app.core.connectors import BudgetExhausted, get_connector
from platform_app.core.connectors.budget import budget_status, consume, used_today
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.data.refresh import add_series, refresh_series
from platform_app.core.jobs import enqueue, run_pending
from platform_app.core.models import ConnectorBudget, IngestRun, Observation
from tests.data_helpers import offline_fred

D1, D2 = date(2026, 10, 5), date(2026, 10, 6)


def _budget(app, **limits):
    app.config["CONNECTOR_DAILY_BUDGETS"] = dict(limits)


def test_parse_daily_budgets():
    assert parse_daily_budgets(None) == {} and parse_daily_budgets(" ") == {}
    assert parse_daily_budgets("tiingo=500, FRED=2000,eia=none") == {"tiingo": 500, "fred": 2000, "eia": None}
    for bad in ("tiingo", "tiingo=-1", "tiingo=lots", "=5"):
        with pytest.raises(RuntimeError, match="CONNECTOR_DAILY_BUDGETS"):
            parse_daily_budgets(bad)


def test_defaults_are_vendor_free_tier_and_config_overrides(app):
    assert get_connector("tiingo").budget_limit == 1000      # Tiingo Starter: 1,000 requests/day
    assert all(get_connector(n).budget_limit for n in ("fred", "eia", "usda"))
    _budget(app, tiingo=25, fred=None)
    assert get_connector("tiingo").budget_limit == 25
    assert get_connector("fred").budget_limit is None
    assert get_connector("tiingo").status()["daily_budget"] == 25


def test_consume_counts_per_day_and_refuses_at_the_limit(app, db):
    assert [consume("tiingo", 3, today=D1) for _ in range(3)] == [1, 2, 3]
    with pytest.raises(BudgetExhausted, match="tiingo daily request budget exhausted: 3 of 3"):
        consume("tiingo", 3, today=D1)
    assert used_today("tiingo", today=D1) == 3            # a refused claim is not counted
    assert consume("tiingo", 3, today=D2) == 1            # a new UTC day starts fresh
    assert consume("fred", 3, today=D1) == 1              # budgets are per connector
    with pytest.raises(BudgetExhausted):
        consume("eia", 0, today=D1)
    rows = {(r.connector, r.day): r.requests for r in db.session.execute(db.select(ConnectorBudget)).scalars()}
    assert rows == {("tiingo", D1): 3, ("tiingo", D2): 1, ("fred", D1): 1}


@pytest.fixture()
def shared_url(app, db, tmp_path):
    """A database URL that a second app (another worker or a restarted process) can open: the
    test database itself on Postgres, a temp file for SQLite (in-memory is per connection)."""
    if db.engine.dialect.name == "sqlite":
        url = f"sqlite:///{tmp_path / 'budget.db'}"
        other = create_app("testing", {"SQLALCHEMY_DATABASE_URI": url})
        with other.app_context():
            db.create_all()
        return url
    return app.config["SQLALCHEMY_DATABASE_URI"]


def _in_new_app(url, fn):
    """Run fn() inside a freshly built app with its own engine and pool, like another process."""
    other = create_app("testing", {"SQLALCHEMY_DATABASE_URI": url})
    with other.app_context():
        try:
            return fn()
        finally:
            db_ = other.extensions["sqlalchemy"]
            db_.session.remove()
            db_.engine.dispose()


def test_budget_survives_restart_and_is_shared_between_processes(shared_url):
    assert _in_new_app(shared_url, lambda: [consume("tiingo", 3, today=D1) for _ in range(2)]) == [1, 2]
    # "restart": a brand new app and engine sees the same count and gets only what is left
    assert _in_new_app(shared_url, lambda: used_today("tiingo", today=D1)) == 2
    assert _in_new_app(shared_url, lambda: consume("tiingo", 3, today=D1)) == 3
    with pytest.raises(BudgetExhausted):
        _in_new_app(shared_url, lambda: consume("tiingo", 3, today=D1))


def test_concurrent_workers_never_overspend(shared_url):
    limit, workers, tries = 7, 6, 5
    other = create_app("testing", {"SQLALCHEMY_DATABASE_URI": shared_url})
    granted, refused, errors = [], [], []

    def worker():
        with other.app_context():
            for _ in range(tries):
                try:
                    granted.append(consume("tiingo", limit, today=D2))
                except BudgetExhausted:
                    refused.append(1)
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with other.app_context():
        other.extensions["sqlalchemy"].engine.dispose()
    assert errors == []
    assert sorted(granted) == list(range(1, limit + 1)) and len(refused) == workers * tries - limit


def test_http_client_refuses_before_sending_and_counts_retries(app, db):
    app.config["FRED_API_KEY"] = "fake-fred-key"
    _budget(app, fred=1)
    fake = FakeTransport().add("/fred/series", status=503)
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep
    conn = get_connector("fred")
    with pytest.raises(BudgetExhausted):
        conn.fetch_series("DGS10")          # 503 uses the only request; the retry is refused
    assert len(fake.calls) == 1 and conn.client.requests == 1
    conn2 = get_connector("fred")
    with pytest.raises(BudgetExhausted):
        conn2.fetch_series("DGS10")
    assert len(fake.calls) == 1 and conn2.client.requests == 0   # nothing sent


def test_refresh_is_refused_up_front_when_budget_would_be_exceeded(app, db):
    fake = offline_fred(app)
    s, _, _ = add_series("fred", "DGS10", fetch_metadata=False)   # needs metadata: about 2 requests
    _budget(app, fred=1)
    run = refresh_series(s, trigger="cli", raise_errors=True)    # never raises for a spent budget
    assert run.status == "budget_exhausted" and "needs about 2" in run.error
    assert run.http_requests == 0 and fake.calls == []
    assert db.session.execute(db.select(db.func.count(Observation.id))).scalar() == 0


def test_refresh_stops_cleanly_when_budget_runs_out_mid_run(app, db):
    fake = offline_fred(app)
    s, _, _ = add_series("fred", "DGS10")                         # metadata fetched: 1 request
    title = s.title
    fake.routes.insert(0, {"path": "/fred/series/observations", "status": 503, "body": b"", "headers": {},
                           "params": {}, "left": 1})
    _budget(app, fred=2)                                          # 1 used; the 503 takes the last one
    run = refresh_series(s, trigger="cli")
    assert run.status == "budget_exhausted" and "2 of 2" in run.error
    assert run.http_requests == 1
    assert db.session.execute(db.select(db.func.count(Observation.id))).scalar() == 0
    assert s.title == title


def test_refresh_job_with_spent_budget_finishes_without_retry(app, db):
    offline_fred(app)
    s, _, _ = add_series("fred", "DGS10", fetch_metadata=False)
    _budget(app, fred=0)
    j = enqueue("refresh_series", series_id=s.id)
    assert run_pending() == 1
    db.session.refresh(j)
    assert j.status == "done" and j.result["status"] == "budget_exhausted"
    last = db.session.execute(db.select(IngestRun).order_by(IngestRun.id.desc())).scalar()
    assert last.status == "budget_exhausted" and last.job_id == j.id


def test_budget_shown_in_api_admin_and_cli(app, client, login, owner, db):
    _budget(app, tiingo=5)
    consume("tiingo", 5)
    assert budget_status(get_connector("tiingo")) == {"daily_budget": 5, "used_today": 1, "remaining_today": 4}
    login(owner)
    tiingo = [c for c in client.get("/api/v1/connectors").json if c["name"] == "tiingo"][0]
    assert (tiingo["daily_budget"], tiingo["used_today"], tiingo["remaining_today"]) == (5, 1, 4)
    page = client.get("/admin/admin_connectors/").get_data(as_text=True)
    assert "1 / 5 used" in page
    out = app.test_cli_runner().invoke(args=["data", "connectors"]).output
    assert "budget 1/5 today" in out
    db.session.add(IngestRun(connector="tiingo", series_key="tiingo:SPY", status="budget_exhausted"))
    db.session.commit()
    runs = client.get("/api/v1/ingest-runs?status=budget_exhausted").json
    assert [r["status"] for r in runs] == ["budget_exhausted"]
