"""Job claims: Postgres uses FOR UPDATE SKIP LOCKED so concurrent workers never share a job;
SQLite keeps the guarded single-worker UPDATE path."""
import threading

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from platform_app.core.jobs import claim_job, enqueue, run_pending
from platform_app.core.models import Job

def _is_pg(db):
    return db.engine.dialect.name == "postgresql"


def test_claim_sql_uses_skip_locked_only_on_postgres(db):
    """The statement compiled for Postgres has FOR UPDATE SKIP LOCKED; SQLite never gets it."""
    jobs = Job.__table__
    pick = select(jobs.c.id).limit(1).with_for_update(skip_locked=True)
    assert "FOR UPDATE SKIP LOCKED" in str(pick.compile(dialect=postgresql.dialect()))
    assert "SKIP LOCKED" not in str(pick.compile(dialect=sqlite.dialect()))  # SQLite drops it
    seen = []

    @event.listens_for(db.engine, "before_cursor_execute")
    def _grab(conn, cursor, statement, params, context, executemany):
        seen.append(statement)
    try:
        enqueue("nightly_digest")
        assert claim_job(db.session, ["nightly_digest"]) is not None
        db.session.commit()
    finally:
        event.remove(db.engine, "before_cursor_execute", _grab)
    claims = [s for s in seen if s.lstrip().upper().startswith("UPDATE JOBS")]
    assert claims, seen
    if _is_pg(db):
        assert "FOR UPDATE SKIP LOCKED" in claims[0]
    else:
        assert all("SKIP LOCKED" not in s and "FOR UPDATE" not in s for s in seen)


def test_claim_takes_oldest_due_job_and_run_pending_still_works(db):
    a, b = enqueue("nightly_digest", dedupe_key="a"), enqueue("nightly_digest", dedupe_key="b")
    assert claim_job(db.session, ["welcome_email"]) is None   # name filter
    assert claim_job(db.session, []) is None
    first = claim_job(db.session, ["nightly_digest"])
    db.session.commit()
    assert first == a.id
    db.session.refresh(a)
    assert (a.status, a.attempts) == ("running", 1)
    assert run_pending() == 1   # only b is left
    db.session.refresh(b)
    assert b.status == "done" and b.attempts == 1


def _pg_only(db):
    if not _is_pg(db):
        pytest.skip("Postgres only: SQLite has no row locks or SKIP LOCKED, and the in-memory test "
                    "database is one shared connection, so concurrent claimers cannot be simulated "
                    "(SQLite is the single-worker path)")


def test_two_concurrent_claimers_on_postgres_get_different_jobs(db):
    """Claimer A holds its row lock (not committed) while claimer B claims: B must skip A's row
    at once and take the next job. Without SKIP LOCKED, B would block on A's row; lock_timeout
    turns that into an error instead of a hang."""
    _pg_only(db)
    ids = [enqueue("nightly_digest", dedupe_key=f"pg-{i}").id for i in range(2)]
    s1, s2 = Session(db.engine), Session(db.engine)
    try:
        s2.execute(text("SET lock_timeout = '2s'"))
        got1 = claim_job(s1, ["nightly_digest"])          # row locked, transaction still open
        got2 = claim_job(s2, ["nightly_digest"])          # must not wait for s1
        assert got1 == ids[0] and got2 == ids[1] and got1 != got2
        assert claim_job(s2, ["nightly_digest"]) is None  # nothing else is due
        s1.commit()
        s2.commit()
    finally:
        s1.close()
        s2.close()
    rows = db.session.execute(db.select(Job.status, Job.attempts).where(Job.id.in_(ids))).all()
    assert sorted(rows) == [("running", 1), ("running", 1)]


def test_many_threads_claim_each_postgres_job_exactly_once(db):
    _pg_only(db)
    ids = {enqueue("nightly_digest", dedupe_key=f"t-{i}").id for i in range(24)}
    claimed, errors = [], []
    start = threading.Barrier(4)
    engine = db.engine   # resolved here: worker threads have no app context

    def worker():
        s = Session(engine)
        try:
            start.wait()
            while True:
                job_id = claim_job(s, ["nightly_digest"])
                if job_id is None:
                    s.commit()
                    return
                s.execute(text("SELECT pg_sleep(0.005)"))  # hold the lock a moment, like a real claim
                s.commit()
                claimed.append(job_id)
        except Exception as exc:  # noqa: BLE001  (reported by the assert below)
            errors.append(exc)
        finally:
            s.close()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not any(t.is_alive() for t in threads)
    assert errors == []
    assert sorted(claimed) == sorted(ids)   # every job once, none twice
