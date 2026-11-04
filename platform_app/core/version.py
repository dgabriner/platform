"""Public GET /version: the deployed commit and the app environment.

The SHA comes from APP_GIT_SHA when that value is exactly 40 hex characters,
otherwise from the first line of the file named by VERSION_FILE. There is no
default path. Nothing else from the environment or the file is returned.
Do not run a shell at request time.
"""
import os
import re
import stat

from flask import Blueprint, current_app, jsonify

# A longer first line is not a SHA. The cap also stops a huge line from being read.
_READ_LIMIT = 64
_SHA = re.compile(r"[0-9a-fA-F]{40}")

bp = Blueprint("version", __name__)


def deployed_sha() -> str | None:
    """40 hex characters from APP_GIT_SHA, else from VERSION_FILE, else None."""
    env = os.environ.get("APP_GIT_SHA")
    if env is not None and _SHA.fullmatch(env):
        return env
    path = os.environ.get("VERSION_FILE")
    if not path:
        return None
    return _sha_from_file(path)


def _sha_from_file(path: str) -> str | None:
    # Non-blocking open so a FIFO or device cannot hang the request; only a
    # regular file is read.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            return None
        with os.fdopen(fd, "rb") as handle:
            blob = handle.readline(_READ_LIMIT)
    except OSError:
        return None
    if b"\n" in blob:
        blob = blob.split(b"\n", 1)[0]
        if blob.endswith(b"\r"):
            blob = blob[:-1]
    elif len(blob) >= _READ_LIMIT:
        return None
    try:
        text = blob.decode("ascii")
    except UnicodeDecodeError:
        return None
    if _SHA.fullmatch(text):
        return text
    return None


@bp.get("/version")
def version():
    sha = deployed_sha()
    resp = jsonify(sha=sha, short=None if sha is None else sha[:7],
                   app_env=current_app.config["ENV_NAME"])
    resp.headers["Cache-Control"] = "no-store"
    return resp
