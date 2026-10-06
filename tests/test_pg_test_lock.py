"""P0.14: one Postgres pytest pass at a time on the shared box."""
import os
import subprocess
import sys
import time

import pytest

import conftest as cf


def test_second_holder_waits_then_times_out_naming_the_holder(tmp_path):
    path = str(tmp_path / "pg.lock")
    first = cf._acquire_pg_test_lock(path, timeout=1)
    try:
        start = time.monotonic()
        with pytest.raises(TimeoutError, match=f"held by pid {os.getpid()}"):
            cf._acquire_pg_test_lock(path, timeout=0.3)
        assert time.monotonic() - start >= 0.25
    finally:
        cf._release_pg_test_lock(first)


def test_lock_is_free_again_after_release(tmp_path):
    path = str(tmp_path / "pg.lock")
    cf._release_pg_test_lock(cf._acquire_pg_test_lock(path, timeout=1))
    again = cf._acquire_pg_test_lock(path, timeout=0.3)
    cf._release_pg_test_lock(again)


def test_lock_is_released_when_the_holder_process_dies(tmp_path):
    """A killed run must not leave the lock stuck: the kernel drops a flock on exit."""
    path = str(tmp_path / "pg.lock")
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import fcntl,sys,time; f=open(sys.argv[1],'a+'); fcntl.flock(f, fcntl.LOCK_EX); "
         "print('held', flush=True); time.sleep(60)", path],
        stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        with pytest.raises(TimeoutError):
            cf._acquire_pg_test_lock(path, timeout=0.2)
    finally:
        holder.kill()
        holder.wait()
    cf._release_pg_test_lock(cf._acquire_pg_test_lock(path, timeout=2))


def test_postgres_session_holds_the_shared_lock():
    if not os.environ.get("TEST_DATABASE_URL", "").startswith("postgres"):
        assert cf._ISOLATED_PG.get("lock") is None  # SQLite runs never queue
        return
    assert cf._ISOLATED_PG.get("lock") is not None
    with pytest.raises(TimeoutError, match=f"held by pid {os.getpid()}"):
        cf._acquire_pg_test_lock(cf.PG_TEST_LOCK, timeout=0.2)
