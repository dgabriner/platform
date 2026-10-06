"""Two real OS processes, standing in for two `flask worker`s, sharing one database:

* Postgres job claims: process A claims a job and keeps its row lock open; process B must
  skip that row at once (FOR UPDATE SKIP LOCKED) and claim the others. Without SKIP LOCKED, B
  would block on A's row; B's lock_timeout turns that into a failure instead of a hang.
* The shared short-window rate limiter: two processes hammer one connector window and
  together never pass more calls than the limit (Postgres and a SQLite file).

Each child is a fresh `python` process that imports platform_app, so nothing is shared with
the test process except the database. Offline; no test touches the network."""
import json
import os
import subprocess
import sys

import pytest
from sqlalchemy import create_engine

from platform_app import BASE_DIR
from platform_app.core.jobs import enqueue
from platform_app.core.models import ConnectorRateLimit, Job

CLAIMER = r"""
import json, os, sys
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from platform_app.core.jobs.queue import claim_job

engine = create_engine(os.environ["P27_DB_URL"])
hold = sys.argv[1] == "hold"
with Session(engine) as s:
    s.execute(text("SET lock_timeout = '3s'"))
    got = []
    while True:
        job_id = claim_job(s, ["nightly_digest"])
        if job_id is None:
            break
        got.append(job_id)
        if hold:
            break                                  # claim one job and keep its row lock
    print(json.dumps({"claimed": got, "pid": os.getpid()}), flush=True)
    if hold:
        sys.stdin.readline()                       # wait for the parent before committing
    s.commit()
engine.dispose()
"""

LIMITER = r"""
import json, os, sys
from sqlalchemy import create_engine
from platform_app.core.connectors.ratelimit import DbRateLimiter, RateLimit

class WouldWait(Exception):
    pass

def refuse(_delay):
    raise WouldWait

engine = create_engine(os.environ["P27_DB_URL"], connect_args=json.loads(os.environ["P27_CONNECT_ARGS"]))
lim = DbRateLimiter("two_process_test", RateLimit(7, 3600), engine, sleep=refuse)
print("ready", flush=True)
sys.stdin.readline()                               # both children start together
granted = 0
for _ in range(10):
    try:
        lim.acquire()
        granted += 1
    except WouldWait:
        pass
print(json.dumps({"granted": granted}), flush=True)
engine.dispose()
"""


def _spawn(script, *args, url, connect_args=None):
    env = dict(os.environ, P27_DB_URL=url, P27_CONNECT_ARGS=json.dumps(connect_args or {}),
               PYTHONPATH=BASE_DIR)
    return subprocess.Popen([sys.executable, "-c", script, *args], cwd=BASE_DIR, env=env, text=True,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _finish(proc, timeout=60):
    out, err = proc.communicate(timeout=timeout)
    assert proc.returncode == 0, err
    return out


def _url(db):
    return db.engine.url.render_as_string(hide_password=False)


def test_two_processes_claim_different_jobs_with_skip_locked(db):
    if db.engine.dialect.name != "postgresql":
        pytest.skip("Postgres only: SQLite has no row locks or SKIP LOCKED (it is the single-worker "
                    "path); the in-memory test database is not visible to other processes")
    ids = [enqueue("nightly_digest", dedupe_key=f"proc-{i}").id for i in range(3)]
    db.session.remove()
    procs = [_spawn(CLAIMER, "hold", url=_url(db))]
    try:
        a = procs[0]
        first = json.loads(a.stdout.readline())   # A holds the lock on its job from here on
        assert first["claimed"] == [ids[0]]
        procs.append(_spawn(CLAIMER, "drain", url=_url(db)))
        second = json.loads(_finish(procs[1], timeout=30))
        assert second["pid"] != first["pid"]
        assert second["claimed"] == ids[1:]       # skipped A's locked row, did not wait for it
        a.stdin.write("commit\n")
        a.stdin.flush()
        _finish(a)
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
    rows = db.session.execute(db.select(Job.id, Job.status, Job.attempts).where(Job.id.in_(ids))).all()
    assert sorted(rows) == [(i, "running", 1) for i in ids]   # each job claimed exactly once


def _two_limiter_processes(url, connect_args=None):
    procs = [_spawn(LIMITER, url=url, connect_args=connect_args) for _ in range(2)]
    try:
        for p in procs:
            assert p.stdout.readline().strip() == "ready"
        for p in procs:
            p.stdin.write("go\n")
            p.stdin.flush()
        return [json.loads(_finish(p))["granted"] for p in procs]
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()


def test_two_processes_share_one_rate_limit_window_on_postgres(db):
    if db.engine.dialect.name != "postgresql":
        pytest.skip("Postgres only here: the in-memory SQLite test database is not visible to other "
                    "processes; the SQLite file variant below covers SQLite")
    db.session.remove()
    granted = _two_limiter_processes(_url(db))
    assert sum(granted) == 7, granted              # 20 attempts, one window of 7
    db.session.expire_all()
    assert len(db.session.get(ConnectorRateLimit, "two_process_test").calls) == 7


def test_two_processes_share_one_rate_limit_window_on_sqlite_file(tmp_path):
    url = f"sqlite:///{tmp_path / 'two_process.db'}"
    engine = create_engine(url)
    ConnectorRateLimit.__table__.create(engine)
    engine.dispose()
    granted = _two_limiter_processes(url, connect_args={"timeout": 15})
    assert sum(granted) == 7, granted
