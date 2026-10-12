"""Rate limiting for connectors: a sliding window of at most `max_calls` requests per
`per_seconds`.

* `DbRateLimiter` (the default inside the app, CONNECTOR_RATE_LIMIT_BACKEND=db) keeps the
  window in the `connector_rate_limits` table, so every process (web workers, several
  `flask worker`s, the CLI) shares one window per connector. Works on SQLite and Postgres.
* `RateLimiter` keeps the window in this process only (outside an app context, with
  CONNECTOR_RATE_LIMIT_BACKEND=memory, or as a fallback if the database cannot be reached),
  so N processes can spend N times the limit.

Limits are set below the vendors' published ones to leave room. This is the short window
only: the daily request count is connectors/budget.py (table connector_budgets), claimed
before the window for every request. See docs/data.md.
"""
import logging
import random
import threading
import time
from collections import deque
from dataclasses import dataclass

from platform_app.core.numbers import NotFiniteError, parse_finite


@dataclass(frozen=True)
class RateLimit:
    max_calls: int
    per_seconds: float

    def __str__(self):
        return f"{self.max_calls} per {self.per_seconds:g}s"


class RateLimiter:
    def __init__(self, limit: RateLimit, clock=time.monotonic, sleep=time.sleep):
        self.limit = limit
        self.clock = clock
        self.sleep = sleep
        self._calls: deque = deque()
        self._lock = threading.Lock()

    def acquire(self) -> float:
        """Block until a call is allowed; returns the seconds waited."""
        waited = 0.0
        while True:
            with self._lock:
                now = self.clock()
                while self._calls and now - self._calls[0] >= self.limit.per_seconds:
                    self._calls.popleft()
                if len(self._calls) < self.limit.max_calls:
                    self._calls.append(now)
                    return waited
                delay = self.limit.per_seconds - (now - self._calls[0])
            self.sleep(delay)
            waited += delay


_LIMITERS: dict = {}
_LIMITERS_LOCK = threading.Lock()


def limiter_for(name: str, limit: RateLimit) -> RateLimiter:
    """One shared limiter per connector name in this process."""
    with _LIMITERS_LOCK:
        lim = _LIMITERS.get(name)
        if lim is None or lim.limit != limit:
            lim = _LIMITERS[name] = RateLimiter(limit)
        return lim


log = logging.getLogger("platform.connectors")


def _is_lock_error(exc) -> bool:
    msg = str(getattr(exc, "orig", exc)).lower()
    return "database is locked" in msg or "database table is locked" in msg


class DbRateLimiter:
    """The same sliding window as RateLimiter, stored in the database and shared by every
    process that uses `engine`.

    Each attempt is one short transaction on its own connection (never the caller's session,
    so it commits nothing of the caller's): it first UPDATEs the connector's row, which locks
    it (a row lock on Postgres, the database write lock on SQLite), then reads the window,
    drops calls older than `per_seconds`, and either records this call or reports how long to
    wait. Concurrent callers are serialized by that lock, so the window is never overspent.
    Times are wall-clock Unix seconds (`time.time`), so hosts sharing one database need synced
    clocks (NTP).

    Callers must not hold a write transaction on a SQLite file while calling it (the same rule
    as budget.consume): the limiter would wait for that lock (then fall back, see
    shared_limiter_for). An in-memory
    SQLite database (tests) has one shared connection, so there the limiter's commit would also
    commit the caller's flushed writes; refresh_series fetches before it writes for both reasons."""

    lock_retry_seconds = 5.0   # SQLite may answer "database is locked" at once under contention

    def __init__(self, name: str, limit: RateLimit, engine, clock=time.time, sleep=time.sleep):
        self.name = name
        self.limit = limit
        self.engine = engine
        self.clock = clock
        self.sleep = sleep

    def acquire(self) -> float:
        """Block until a call is allowed; returns the seconds waited."""
        waited = 0.0
        while True:
            delay = self._try_take()
            if delay <= 0:
                return waited
            self.sleep(delay)
            waited += delay

    def _try_take(self) -> float:
        from sqlalchemy.exc import OperationalError
        give_up = time.monotonic() + self.lock_retry_seconds
        while True:
            try:
                with self.engine.begin() as conn:
                    return self._take(conn)
            except OperationalError as exc:
                if not _is_lock_error(exc) or time.monotonic() > give_up:
                    raise
                time.sleep(random.uniform(0.005, 0.05))  # brief jitter, then retry the transaction

    def _take(self, conn) -> float:
        from sqlalchemy import select, update
        from sqlalchemy.dialects import postgresql, sqlite

        from platform_app.core.models import ConnectorRateLimit
        from platform_app.core.utils import utcnow
        t = ConnectorRateLimit.__table__
        lock = update(t).where(t.c.connector == self.name).values(updated_at=utcnow())
        if conn.execute(lock).rowcount == 0:   # first use of this connector: create its row
            insert = postgresql.insert if conn.dialect.name == "postgresql" else sqlite.insert
            conn.execute(insert(t).values(connector=self.name, calls=[], updated_at=utcnow())
                         .on_conflict_do_nothing(index_elements=[t.c.connector]))
            conn.execute(lock)
        calls = conn.execute(select(t.c.calls).where(t.c.connector == self.name)).scalar() or []
        now = self.clock()   # read after taking the lock, so time spent waiting for it counts
        per = self.limit.per_seconds
        window = []
        for c in calls:
            try:
                stamp = parse_finite(c, field="call")
            except NotFiniteError:
                log.warning("rate limit: skipped non-finite timestamp")
                continue
            if now - stamp < per:
                window.append(stamp)
        window.sort()
        if len(window) < self.limit.max_calls:
            window.append(now)
            conn.execute(update(t).where(t.c.connector == self.name)
                         .values(calls=window[-self.limit.max_calls:]))
            return 0.0
        return min(max(per - (now - window[0]), 0.001), per)


def shared_limiter_for(name: str, limit: RateLimit):
    """The limiter connectors use: database-backed inside an app context (unless
    CONNECTOR_RATE_LIMIT_BACKEND=memory), otherwise the per-process one."""
    from flask import current_app, has_app_context
    if has_app_context() and current_app.config.get("CONNECTOR_RATE_LIMIT_BACKEND", "db") == "db":
        from platform_app.core.extensions import db
        return _FallbackLimiter(DbRateLimiter(name, limit, db.engine), limiter_for(name, limit))
    return limiter_for(name, limit)


class _FallbackLimiter:
    """Use the shared limiter; if the database fails, log it and use the process limiter."""

    def __init__(self, shared, local):
        self.shared, self.local = shared, local

    def acquire(self) -> float:
        from sqlalchemy.exc import SQLAlchemyError
        try:
            return self.shared.acquire()
        except SQLAlchemyError as exc:
            log.warning("shared rate limit unavailable; using the per-process limit",
                        extra={"connector": self.shared.name, "error": str(exc).splitlines()[0]})
            return self.local.acquire()
