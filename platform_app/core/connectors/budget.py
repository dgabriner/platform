"""Per-connector daily request budget, stored in the database (table connector_budgets).

Every HTTP request a connector makes (retries included, since vendors count them) first
claims one unit of today's budget with a single atomic statement:

    INSERT INTO connector_budgets (connector, day, requests) VALUES (:name, :today, 1)
    ON CONFLICT (connector, day) DO UPDATE SET requests = requests + 1
    WHERE connector_budgets.requests < :limit
    RETURNING requests

No row back means the budget is spent and BudgetExhausted is raised before any request is
sent. The statement runs on its own short transaction (never the caller's session), so the
count is visible to every web worker and `flask worker` at once and survives restarts.
Days are UTC days. Limits: Connector.daily_budget (the vendor free-tier limit), overridden by
CONNECTOR_DAILY_BUDGETS, e.g. "tiingo=500,fred=2000".

In-memory SQLite (tests) has one shared connection, so the claim's commit would also commit
the caller's flushed writes; refresh_series fetches everything before it writes for that reason.
"""
from datetime import date, datetime, timezone

from platform_app.core.connectors.base import BudgetExhausted
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow


def utc_today() -> date:
    return datetime.now(timezone.utc).date()


def exhausted_message(name: str, limit: int, used: int | None = None, needed: int | None = None) -> str:
    used = limit if used is None else used
    msg = f"{name} daily request budget exhausted: {used} of {limit} used today (UTC)"
    if needed is not None:
        msg += f", this refresh needs about {needed}"
    return msg + "; it resets at 00:00 UTC (raise it with CONNECTOR_DAILY_BUDGETS)"


def used_today(name: str, *, today: date | None = None) -> int:
    from platform_app.core.models import ConnectorBudget
    t = ConnectorBudget.__table__
    with db.engine.connect() as conn:
        n = conn.execute(db.select(t.c.requests).where(t.c.connector == name, t.c.day == (today or utc_today()))
                         ).scalar()
    return int(n or 0)


def consume(name: str, limit: int, *, today: date | None = None) -> int:
    """Claim one request from today's budget; returns the count including this one.
    Raises BudgetExhausted (nothing is counted) when `limit` requests were already made.

    Callers must not hold a write transaction on file SQLite while calling this. The claim
    commits on its own connection, and SQLite has one database-wide write lock: it would wait
    for the caller's lock (and fail with "database is locked" after the busy timeout) instead
    of counting. refresh_series fetches everything before it writes any row for this reason;
    the shared rate limiter (ratelimit.DbRateLimiter) has the same rule."""
    from sqlalchemy.dialects import postgresql, sqlite

    from platform_app.core.models import ConnectorBudget
    today = today or utc_today()
    if limit <= 0:
        raise BudgetExhausted(exhausted_message(name, limit, used=used_today(name, today=today)))
    t = ConnectorBudget.__table__
    now = utcnow()
    with db.engine.begin() as conn:
        dialect = conn.dialect.name
        if dialect in ("postgresql", "sqlite"):
            insert = postgresql.insert if dialect == "postgresql" else sqlite.insert
            stmt = insert(t).values(connector=name, day=today, requests=1, updated_at=now)
            stmt = stmt.on_conflict_do_update(
                index_elements=[t.c.connector, t.c.day],
                set_={"requests": t.c.requests + 1, "updated_at": stmt.excluded.updated_at},
                where=t.c.requests < limit,
            ).returning(t.c.requests)
            row = conn.execute(stmt).first()
        else:  # portable fallback: make sure today's row exists, then a guarded UPDATE
            key = (t.c.connector == name) & (t.c.day == today)
            if conn.execute(db.select(t.c.id).where(key)).first() is None:
                conn.execute(db.insert(t).values(connector=name, day=today, requests=0, updated_at=now))
            res = conn.execute(db.update(t).where(key, t.c.requests < limit)
                               .values(requests=t.c.requests + 1, updated_at=now))
            row = conn.execute(db.select(t.c.requests).where(key)).first() if res.rowcount else None
    if row is None:
        raise BudgetExhausted(exhausted_message(name, limit))
    return int(row[0])


def check_budget(connector, needed: int, *, today: date | None = None) -> None:
    """Refuse up front a refresh that would need more requests than are left today."""
    limit = connector.budget_limit
    if limit is None:
        return
    used = used_today(connector.name, today=today)
    if limit - used < needed:
        raise BudgetExhausted(exhausted_message(connector.name, limit, used=used, needed=needed))


def budget_status(connector, *, today: date | None = None) -> dict:
    limit = connector.budget_limit
    used = used_today(connector.name, today=today)
    return {"daily_budget": limit, "used_today": used,
            "remaining_today": None if limit is None else max(limit - used, 0)}
