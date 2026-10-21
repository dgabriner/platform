"""The SQLite claim race (queue.py claim_job, SQLite branch), with two real OS processes.

Both processes read the same candidate job ids, then a barrier holds each one between its
candidate SELECT and its guarded `UPDATE ... WHERE id = ? AND status = 'queued'`. Only after
both have read are they let go, so both try to claim the same first job. SQLite lets one
writer in at a time: the second UPDATE waits for the first to commit, then matches 0 rows,
and `rowcount == 1` sends it on to the next candidate. Without the status check in that UPDATE
(mutant M5b) both processes claim the first job. Run in rollback journal and WAL mode.

The barrier is the parent: each child prints `selected` and waits for one line on stdin. Every
wait has a timeout, and a child that is still running at the end is killed by its own pid."""
import json
import os
import selectors
import sqlite3
import subprocess
import sys
import time

import pytest

from platform_app import BASE_DIR, create_app
from platform_app.core.extensions import db as _db
from platform_app.core.jobs import enqueue
from platform_app.core.models import Job
from platform_app.core.workspaces import ensure_default_workspace

BARRIER_SECONDS = 30

CLAIMER = r"""
import json, os, sys
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select
from platform_app.core.jobs.queue import claim_job


class HeldAfterSelect(Session):
    # Hold at the barrier right after the candidate SELECT has been read in full.
    held = False

    def execute(self, statement, *args, **kwargs):
        result = super().execute(statement, *args, **kwargs)
        if isinstance(statement, Select) and not self.held:
            self.held = True
            frozen = result.freeze()           # read every candidate row before waiting
            print("selected", flush=True)
            if sys.stdin.readline() != "go\n":
                print(json.dumps({"error": "barrier broken"}), flush=True)
                sys.exit(3)
            return frozen()
        return result


engine = create_engine(os.environ["RACE_DB_URL"], connect_args={"timeout": 15})
with HeldAfterSelect(engine) as s:
    got = claim_job(s, ["nightly_digest"])
    s.commit()
print(json.dumps({"claimed": got, "pid": os.getpid()}), flush=True)
engine.dispose()
"""


def _spawn(url):
    env = dict(os.environ, RACE_DB_URL=url, PYTHONPATH=BASE_DIR)
    return subprocess.Popen([sys.executable, "-c", CLAIMER], cwd=BASE_DIR, env=env, text=True,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _wait_for_line(proc, want, deadline):
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0 or not sel.select(timeout=left):
                raise AssertionError(f"child {proc.pid} never printed {want!r} (barrier timeout)")
            line = proc.stdout.readline()
            if not line:
                raise AssertionError(f"child {proc.pid} exited before {want!r}: {proc.stderr.read()}")
            if line.strip() == want:
                return
    finally:
        sel.close()


def _race(url):
    procs = [_spawn(url), _spawn(url)]
    try:
        deadline = time.monotonic() + BARRIER_SECONDS
        for proc in procs:
            _wait_for_line(proc, "selected", deadline)   # both have read the candidates
        for proc in procs:
            proc.stdin.write("go\n")
            proc.stdin.flush()
        results = []
        for proc in procs:
            out, err = proc.communicate(timeout=BARRIER_SECONDS)
            assert proc.returncode == 0, err
            results.append(json.loads(out.strip().splitlines()[-1]))
        return results
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.kill()  # our own child, by its own pid
                proc.wait(timeout=10)


@pytest.mark.parametrize("journal", ["delete", "wal"])
def test_two_processes_past_the_select_never_claim_one_job(tmp_path, journal):
    path = tmp_path / f"race-{journal}.db"
    url = f"sqlite:///{path}"
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": url})
    with app.app_context():
        _db.create_all()
        ensure_default_workspace()
        _db.session.commit()
        ids = [enqueue("nightly_digest").id, enqueue("nightly_digest").id]
        _db.session.remove()
        _db.engine.dispose()
    conn = sqlite3.connect(path)
    assert conn.execute(f"PRAGMA journal_mode={journal}").fetchone()[0] == journal
    conn.close()

    results = _race(url)

    claimed = sorted(r["claimed"] for r in results)
    assert claimed == sorted(ids), f"{journal}: both processes claimed {claimed}"
    with app.app_context():
        rows = {j.id: j for j in _db.session.execute(_db.select(Job)).scalars()}
        assert [(rows[i].status, rows[i].attempts) for i in ids] == [("running", 1), ("running", 1)]
        _db.session.remove()
        _db.engine.dispose()
