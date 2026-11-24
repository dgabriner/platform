#!/usr/bin/env python3
"""Box-wide host lock for every probe from this box to Danny's DreamHost sites.

DreamHost's shared-host blocker scores the box's single IP across platform.sourflour.org,
bakery.sourflour.org and staging.sourflour.org together (HTTP 429, Retry-After 300,
copper-block-reason: OverClassSpam), and any request made during a block extends it. So every
caller on the box (post_deploy_check.py, scripts/host_curl.sh) goes through ONE state dir:

- an exclusive flock, so probes from different callers never overlap;
- a minimum gap between probes, across all hosts (HOST_LOCK_MIN_GAP_S, default 2 s);
- a quiet window: a host-block 429 sets quiet_until = now + max(Retry-After, time left),
  capped at QUIET_WINDOW_CAP_S (15 min) from now. While it is open every caller skips the
  probe and reports "QUIET: host quiet window until <time>".

A 429 is a host block when it carries copper-block-reason or Retry-After. A missing or
unparseable Retry-After on a host block counts as DEFAULT_RETRY_AFTER_S (300). Retry-After may be
seconds or an HTTP date. A plain 429 with neither header (the bakery app's own
client_error_api.php beacon limit) is app-only: it is recorded, but opens no window.

State dir: HOST_LOCK_DIR, default /workspace/hello-db-status/host-lock (outside every repo).

CLI (used by scripts/host_curl.sh):
  host_lock.py curl <curl args...>   run curl under the lock; exit EXIT_QUIET (75) when skipped
  host_lock.py status                print the window and the last 429 seen
"""
import contextlib
import fcntl
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

DEFAULT_DIR = "/workspace/hello-db-status/host-lock"
HOSTS = ("platform.sourflour.org", "bakery.sourflour.org", "staging.sourflour.org")  # one shared IP
DEFAULT_RETRY_AFTER_S = 300.0  # host block with no usable Retry-After
QUIET_WINDOW_CAP_S = 900.0  # a window never reaches more than 15 min past the 429 that set it
DEFAULT_MIN_GAP_S = 2.0
DEFAULT_LOCK_WAIT_S = 120.0
EXIT_QUIET = 75  # host_curl.sh: skipped, quiet window open (EX_TEMPFAIL)
EXIT_LOCK_BUSY = 76  # host_curl.sh: could not get the lock in time
HOST_BLOCK = "host_block"
APP_ONLY = "app_only"

now = time.time  # injectable: tests swap in a fake clock
sleep = time.sleep  # injectable


class QuietWindow(Exception):
    """The box-wide quiet window is open; no probe was sent."""

    def __init__(self, until, reason=""):
        self.until = until
        self.reason = reason
        super().__init__(quiet_text(until, reason))


class LockBusy(Exception):
    """Another caller held the host lock for longer than the wait limit."""


def state_dir():
    return os.environ.get("HOST_LOCK_DIR") or DEFAULT_DIR


def _env_float(name, default):
    try:
        v = float(os.environ.get(name, default))
    except ValueError:
        return default
    return v if math.isfinite(v) and v >= 0 else default


def min_gap():
    return _env_float("HOST_LOCK_MIN_GAP_S", DEFAULT_MIN_GAP_S)


def lock_wait():
    return _env_float("HOST_LOCK_WAIT_S", DEFAULT_LOCK_WAIT_S)


def clock_text(ts):
    return datetime.fromtimestamp(ts).astimezone().strftime("%-I:%M %p %Z")


def quiet_text(until, reason=""):
    return f"QUIET: host quiet window until {clock_text(until)}" + (f" ({reason})" if reason else "")


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else 0.0


def _load():
    try:
        with open(os.path.join(state_dir(), "state.json")) as f:
            st = json.load(f)
    except (OSError, ValueError):
        return {}
    return st if isinstance(st, dict) else {}


def _save(st):
    d = state_dir()
    tmp = os.path.join(d, "state.json.tmp")
    with open(tmp, "w") as f:
        json.dump(st, f, indent=1, sort_keys=True)
    os.replace(tmp, os.path.join(d, "state.json"))


def quiet_until(st=None):
    """Epoch end of the open window, or 0. A window is never trusted past set_at + cap."""
    st = _load() if st is None else st
    until = _num(st.get("quiet_until"))
    set_at = _num(st.get("quiet_set_at"))
    until = min(until, set_at + QUIET_WINDOW_CAP_S)
    return until if until > now() else 0.0


def quiet_message(st=None):
    """'QUIET: ...' while the window is open, else ''. Reads without the lock (a cheap pre-check)."""
    st = _load() if st is None else st
    until = quiet_until(st)
    return quiet_text(until, str(st.get("quiet_reason", ""))[:120]) if until else ""


def _lower(headers):
    return {str(k).lower(): v for k, v in (headers or {}).items()}


def classify(status, headers):
    """HOST_BLOCK, APP_ONLY or None (not a 429)."""
    if status != 429:
        return None
    h = _lower(headers)
    return HOST_BLOCK if ("copper-block-reason" in h or "retry-after" in h) else APP_ONLY


def retry_after_seconds(headers):
    """Retry-After as seconds (number or HTTP date, a past date is 0), or None if missing or bad."""
    raw = str(_lower(headers).get("retry-after", "")).strip()
    if not raw:
        return None
    try:
        v = float(raw)
    except ValueError:
        try:
            dt = parsedate_to_datetime(raw)
        except (TypeError, ValueError, IndexError):
            return None
        if dt is None or dt.tzinfo is None:
            return None
        return max(0.0, dt.timestamp() - now())
    return v if math.isfinite(v) and v >= 0 else None


def host_block_seconds(headers):
    v = retry_after_seconds(headers)
    return DEFAULT_RETRY_AFTER_S if v is None else v


def note_response(st, host, status, headers):
    """Record one answer in the state dict. Returns the 429 kind or None."""
    kind = classify(status, headers)
    if kind is None:
        return None
    t = now()
    h = _lower(headers)
    entry = {"at": t, "host": host, "kind": kind,
             "copper_block_reason": str(h.get("copper-block-reason", ""))[:80],
             "retry_after_raw": str(h.get("retry-after", ""))[:80]}
    if kind == APP_ONLY:
        st["last_app_429"] = entry
        return kind
    secs = host_block_seconds(headers)
    entry["retry_after_s"] = secs
    st["last_host_block"] = entry
    st["longest_retry_after_s"] = max(_num(st.get("longest_retry_after_s")), secs)
    left = max(0.0, quiet_until(st) - t)
    until = t + min(max(secs, left), QUIET_WINDOW_CAP_S)
    if until > quiet_until(st):
        reason = f"429 from {host}"
        if entry["copper_block_reason"]:
            reason += f", copper-block-reason {entry['copper_block_reason']}"
        st.update(quiet_until=until, quiet_set_at=t, quiet_reason=reason)
    return kind


@contextlib.contextmanager
def _locked():
    d = state_dir()
    os.makedirs(d, exist_ok=True)
    deadline = time.monotonic() + lock_wait()
    with open(os.path.join(d, "lock"), "a") as fh:
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise LockBusy(f"host lock busy for over {lock_wait():.0f} s; no probe sent") from None
                time.sleep(0.1)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def run_probe(host, fn):
    """Run fn() under the box-wide lock and return its result.

    fn returns a tuple whose first two items are (status or None, headers dict). Raises
    QuietWindow (nothing sent) while the window is open, LockBusy if the lock never frees.
    """
    with _locked():
        st = _load()
        until = quiet_until(st)
        if until:
            raise QuietWindow(until, str(st.get("quiet_reason", ""))[:120])
        wait = _num(st.get("last_probe_end")) + min_gap() - now()
        if wait > 0:
            sleep(min(wait, min_gap()))
        try:
            out = fn()
        finally:
            st["last_probe_end"] = now()
            _save(st)
        note_response(st, host, out[0], out[1])
        st["last_probe_end"] = now()
        _save(st)
        return out


def _url_host(args):
    for a in args:
        if a.startswith(("http://", "https://")):
            return urlparse(a).hostname or ""
    return ""


def _parse_header_file(path):
    """(last status or None, headers of the last response block)."""
    status, headers = None, {}
    try:
        with open(path, encoding="latin-1") as f:
            lines = f.read(65536).splitlines()
    except OSError:
        return None, {}
    for ln in lines:
        if ln.startswith("HTTP/"):
            parts = ln.split()
            status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
            headers = {}
        elif ":" in ln:
            k, v = ln.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return status, headers


def curl_main(args):
    if any(a in ("-D", "--dump-header") or a.startswith("--dump-header=") for a in args):
        print("host_curl: do not pass -D/--dump-header; host_curl adds its own", file=sys.stderr)
        return 2
    host = _url_host(args)
    if not host:
        print("host_curl: no http(s) URL in the curl arguments", file=sys.stderr)
        return 2
    curl = os.environ.get("HOST_CURL_BIN") or shutil.which("curl")
    if not curl:
        print("host_curl: curl not found", file=sys.stderr)
        return 127
    fd, hdr = tempfile.mkstemp(prefix="host-curl-")
    os.close(fd)
    try:
        def fn():
            rc = subprocess.run([curl, *args, "-D", hdr]).returncode
            status, headers = _parse_header_file(hdr)
            return status, headers, rc

        try:
            status, headers, rc = run_probe(host, fn)
        except QuietWindow as q:
            print(f"host_curl: {q}; no request sent", file=sys.stderr)
            return EXIT_QUIET
        except LockBusy as e:
            print(f"host_curl: {e}", file=sys.stderr)
            return EXIT_LOCK_BUSY
        kind = classify(status, headers)
        if kind == HOST_BLOCK:
            print(f"host_curl: HTTP 429 host block from {host}; {quiet_message() or 'no window'}", file=sys.stderr)
        elif kind == APP_ONLY:
            print(f"host_curl: HTTP 429 app-only from {host} (no host headers); no box-wide window", file=sys.stderr)
        return rc
    finally:
        os.unlink(hdr)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["curl"]:
        return curl_main(argv[1:])
    if argv[:1] == ["status"]:
        st = _load()
        print(quiet_message(st) or "no quiet window open")
        print(f"longest Retry-After seen: {_num(st.get('longest_retry_after_s')):.0f} s")
        for k in ("last_host_block", "last_app_429"):
            e = st.get(k)
            if isinstance(e, dict):
                print(f"{k}: {e.get('host')} at {clock_text(_num(e.get('at')))}")
        return 0
    print("usage: host_lock.py curl <curl args...> | host_lock.py status", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
