"""Environment for a subprocess a host-lock or checker test spawns.

tests/conftest.py sets HOST_LOCK_DIR and STATUS_DIR under tmp_path for every test. child_env
copies os.environ (so the child inherits both) and refuses to return an env whose HOST_LOCK_DIR
or STATUS_DIR is missing or points into the real /workspace/hello-db-status tree, so no spawned
host_lock.py, host_curl.sh or checker can write the real host-lock or health dirs.
"""
import os

REAL_STATUS_DIR = os.path.realpath("/workspace/hello-db-status")


def _is_real(path):
    p = os.path.realpath(path)
    return p == REAL_STATUS_DIR or p.startswith(REAL_STATUS_DIR + os.sep)


def child_env(**extra):
    env = dict(os.environ)
    env.update(extra)
    for key in ("HOST_LOCK_DIR", "STATUS_DIR"):
        val = env.get(key, "")
        if not val or _is_real(val):
            raise AssertionError(f"refusing to spawn: {key}={val!r} is not an isolated tmp dir")
    return env
