"""Shared (database-backed) connector rate limit: several limiters, standing in for several
worker processes, share one short window per connector. Offline; no test touches the network."""
import threading

import pytest
from sqlalchemy import create_engine

from platform_app.core.connectors import DbRateLimiter, RateLimit
from platform_app.core.connectors.http import HttpClient
from platform_app.core.connectors.ratelimit import RateLimiter, shared_limiter_for
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.models import ConnectorRateLimit


class FakeClock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _row(db, name):
    db.session.expire_all()
    return db.session.get(ConnectorRateLimit, name)


def test_two_limiters_share_one_budget(db):
    """Limiter B (another process) must wait for calls limiter A already made."""
    clock = FakeClock()
    a = DbRateLimiter("budget_test", RateLimit(3, 10), db.engine, clock=clock, sleep=clock.sleep)
    b = DbRateLimiter("budget_test", RateLimit(3, 10), db.engine, clock=clock, sleep=clock.sleep)
    assert [a.acquire(), a.acquire(), b.acquire()] == [0, 0, 0]
    assert b.acquire() == pytest.approx(10)   # the window is full of a's and b's calls
    # now t0 + 10: the first three aged out; fill the window again, then a must wait for b
    assert [a.acquire(), b.acquire()] == [0, 0]
    clock.t += 4
    assert a.acquire() == pytest.approx(6)    # oldest call of the window (t0 + 10) ages out at t0 + 20
    other = DbRateLimiter("other_test", RateLimit(3, 10), db.engine, clock=clock, sleep=clock.sleep)
    assert other.acquire() == 0               # budgets are per connector
    row = _row(db, "budget_test")
    assert row.calls == [clock.t]   # older calls were pruned from the window


def test_limiter_never_commits_the_callers_session(db):
    """The limiter uses its own connection, so the caller's pending work stays uncommitted."""
    if db.engine.dialect.name != "postgresql":
        pytest.skip("Postgres only: the in-memory SQLite test database has a single connection, "
                    "which the limiter shares (refresh_series makes no writes while it fetches)")
    from platform_app.core.models import Series
    db.session.add(Series(source="fred", external_id="PENDING"))
    db.session.flush()
    DbRateLimiter("own_conn_test", RateLimit(5, 10), db.engine).acquire()
    db.session.rollback()
    assert db.session.execute(db.select(Series).filter_by(external_id="PENDING")).scalar() is None


def test_http_client_uses_the_shared_window_and_daily_budget(app, db):
    """Requests are counted once, in connector_budgets (the daily budget); the window table
    only holds the recent call times."""
    from platform_app.core.connectors import Connector
    from platform_app.core.connectors.budget import used_today

    class Limited(Connector):
        name = "limited_test"
        rate_limit = RateLimit(50, 60)
        daily_budget = 100

    fake = FakeTransport().add("/x", json_body={"ok": True})
    client = HttpClient(Limited({}), transport=fake, sleep=fake.sleep)
    for _ in range(3):
        assert client.get_json("https://example.invalid/x") == (200, {"ok": True})
    assert len(_row(db, "limited_test").calls) == 3
    assert used_today("limited_test") == 3
    assert not hasattr(ConnectorRateLimit, "total_calls")   # no second request counter
    app.config["CONNECTOR_RATE_LIMIT_BACKEND"] = "memory"
    assert isinstance(shared_limiter_for("limited_test", RateLimit(50, 60)), RateLimiter)


def test_falls_back_to_process_limit_if_the_table_is_missing(app, db, caplog):
    ConnectorRateLimit.__table__.drop(db.engine)
    try:
        assert shared_limiter_for("fallback_test", RateLimit(5, 10)).acquire() == 0
        assert "using the per-process limit" in caplog.text
    finally:
        ConnectorRateLimit.__table__.create(db.engine)


def _hammer(engines, limit, attempts):
    """Each engine (a separate pool, like a separate process) runs one thread that tries
    `attempts` calls; a call that would have to wait is counted as refused."""
    granted, errors = [], []

    class WouldWait(Exception):
        pass

    def refuse(_delay):
        raise WouldWait

    start = threading.Barrier(len(engines))

    def worker(engine):
        lim = DbRateLimiter("hammer_test", limit, engine, sleep=refuse)
        start.wait()
        for _ in range(attempts):
            try:
                lim.acquire()
                granted.append(1)
            except WouldWait:
                pass
            except Exception as exc:  # noqa: BLE001  (reported by the caller's assert)
                errors.append(exc)

    threads = [threading.Thread(target=worker, args=(e,)) for e in engines]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not any(t.is_alive() for t in threads)
    return len(granted), errors


def test_concurrent_processes_never_overspend_on_sqlite_file(tmp_path):
    """Four engines on one SQLite file (four processes in effect) share a budget of 7."""
    url = f"sqlite:///{tmp_path / 'ratelimit.db'}"
    engines = [create_engine(url, connect_args={"timeout": 15}) for _ in range(4)]
    ConnectorRateLimit.__table__.create(engines[0])
    try:
        granted, errors = _hammer(engines, RateLimit(7, 3600), attempts=5)
    finally:
        for e in engines:
            e.dispose()
    assert errors == [] and granted == 7


def test_concurrent_processes_never_overspend_on_postgres(db):
    if db.engine.dialect.name != "postgresql":
        pytest.skip("Postgres only: the SQLite test database is in memory (one shared connection); "
                    "the SQLite file variant above covers SQLite")
    engines = [create_engine(db.engine.url) for _ in range(4)]
    try:
        granted, errors = _hammer(engines, RateLimit(7, 3600), attempts=5)
    finally:
        for e in engines:
            e.dispose()
    assert errors == [] and granted == 7
