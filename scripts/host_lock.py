#!/usr/bin/env python3
"""Box-wide host lock for every probe from this box to Danny's DreamHost sites.

DreamHost's shared-host blocker scores the box's single IP across platform, bakery, staging, todo
and the apex and www of sourflour.org, and victoriasf.com and www.victoriasf.com, together (HTTP 429, Retry-After 300,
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

Caller log: every lock event (probe sent, or skipped because of the quiet window, a busy lock, a
state IO problem or an unrunnable curl) appends ONE JSON line to callers.jsonl in the state dir, so
we can see who calls the DreamHost hosts. Fields: ts (Pacific time, ISO with offset), epoch,
caller {script, pid, ppid, parent, tag}, host, group (true when the host is in HOSTS; HOSTS only
sets this field, it is not a gate: unknown hosts are still locked, not refused), path (no query
string, no fragment, no ;params per path segment, so /a;x=1/b/c logs as /a/b/c), outcome (sent
or skipped), reason (quiet, busy, io, exec; empty when sent), status (HTTP status or null),
copper_block_reason and retry_after (only when the answer had them; each is cut to 80 characters). No cookie, auth header, query string or curl argument is ever logged. Callers
may set HOST_LOCK_CALLER to a short tag (letters, digits and . _ : -, 64 characters at most;
anything else becomes _). The log rotates to callers.jsonl.1 at 1 MB (one old file kept). Lines
are written with one O_APPEND | O_NOFOLLOW write under a log flock. The box-wide probe lock
file (lock), callers.lock and callers.jsonl share one open helper: lstat refuses a symlink,
an existing regular file we own that lacks owner read+write (a leftover 0400, 0200 or
0000 file) is repaired to 0600 before the write open, and the write open itself uses
O_NOFOLLOW and fchmod 0600 after open, so a strict umask cannot leave a new file 0400 and block
later writes. The repair opens the path O_PATH | O_NOFOLLOW, checks fstat is still a regular
file we own, and chmods /proc/self/fd/<fd> (this Linux does not implement
os.chmod(..., follow_symlinks=False), and O_RDONLY cannot open 0200 or 0000). A symlink at lock is refused (the target is not followed or chmod'd) and no probe
is sent (HostLockIOError; the wrapper exits 113). A leftover 0400, 0200 or 0000 lock is repaired to 0600 and
the flock still works. state.json is read with lstat plus O_RDONLY | O_NOFOLLOW. A symlink
or non-regular file at state.json is treated as a missing or corrupt state (an empty dict):
the target is not followed, and the reader is not crashed. state.json.tmp is unlinked if it
already exists (a leftover symlink is removed, not followed) and then created with
O_CREAT | O_EXCL | O_NOFOLLOW. os.replace onto state.json replaces a symlink at that name and
does not write through the target. A symlink at the state dir path is refused (the target is
not followed or chmod'd) and no probe is sent (HostLockIOError; the wrapper exits 113).
HOST_LOCK_DIR still overrides the path, including in tests. state.json may also hold refused_probes_last, a per-host epoch of the last refused-path probe send, written with the same load and save helpers. A symlink at callers.lock or callers.jsonl only drops the log line (the
target is not followed or chmod'd, the caller is not crashed). A failed log write never stops or changes a
probe. The first busy callers.lock drop in a process waits up to CALLER_LOG_LOCK_WAIT_S (2 s);
later writes in that process skip the wait (one non-blocking try) so a stuck log lock cannot add
2 s per event. A successful lock acquire clears that busy flag, so a long-lived process waits
again after a brief contention instead of dropping later lines. Callers
that must not stall can pass a shorter host-lock wait: run_probe(wait=...), the
`--lock-wait SECONDS` option of the curl command, or HOST_LOCK_WAIT_S.

CLI (used by scripts/host_curl.sh):
  host_lock.py curl [--lock-wait SECONDS] <curl args...>
                                     run curl under the lock (--lock-wait must come first). Exit: curl's own code (any code
                                     under 100 is curl's own, including 77 for a bad CA cert),
                                     110 skipped (quiet window open), 111 lock busy, 124 curl
                                     timed out (same as hung git), 113 lock dir unusable, 127
                                     curl not found or could not be executed, 2 usage
  host_lock.py status                print the window and the last 429 seen. Exit 0, or 113
                                     when the lock dir is unusable
"""
import contextlib
import errno
import fcntl
import json
import math
import re
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from urllib.parse import urlparse, urlsplit

DEFAULT_DIR = "/workspace/hello-db-status/host-lock"
# Names used only for the log's group field (true when the host is in this list). The lock and
# the quiet window apply to every host a caller asks for, including ones not in this list.
HOSTS = ("platform.sourflour.org", "bakery.sourflour.org", "staging.sourflour.org",
         "sourflour.org", "www.sourflour.org", "todo.sourflour.org",
         "victoriasf.com", "www.victoriasf.com")
CALLER_LOG_NAME = "callers.jsonl"
CALLER_LOG_MAX_BYTES = 1024 * 1024  # rotate to callers.jsonl.1 past this (one old file kept)
CALLER_LOG_LOCK_WAIT_S = 2.0  # most a probe waits to write its log line; then the line is dropped
TAG_MAX = 64
PATH_MAX = 200
DEFAULT_RETRY_AFTER_S = 300.0  # host block with no usable Retry-After
QUIET_WINDOW_CAP_S = 900.0  # a window never reaches more than 15 min past the 429 that set it
DEFAULT_MIN_GAP_S = 2.0
DEFAULT_LOCK_WAIT_S = 120.0
EXIT_QUIET = 110  # host_curl.sh: skipped, quiet window open (outside curl's 0-99 range)
EXIT_LOCK_BUSY = 111  # host_curl.sh: could not get the lock in time
EXIT_CURL_TIMEOUT = 124  # host_curl.sh: curl ran past HOST_CURL_TIMEOUT_S and was killed (same as hung git)
EXIT_LOCK_IO = 113  # host_curl.sh: the lock dir or state file could not be used
EXIT_CURL_EXEC = 127  # host_curl.sh: curl not found, or HOST_CURL_BIN could not be executed
DEFAULT_CURL_MAX_TIME_S = 60  # --max-time host_curl adds when the caller passed none
DEFAULT_CURL_TIMEOUT_S = 90.0  # hard cap on the curl process while it holds the lock
SET_AT_SKEW_S = 5.0  # a quiet_set_at this far ahead of now is still trusted (clock step back)
REFUSED_PROBES_CAP_S = 3600.0  # refused-path probes at most once per host per 60 minutes
REFUSED_PROBES_LAST_KEY = "refused_probes_last"
HOST_BLOCK = "host_block"
APP_ONLY = "app_only"

now = time.time  # injectable: tests swap in a fake clock
sleep = time.sleep  # injectable
_state_unusable = False  # after a failed state write, later probes in this process fail closed
_log_warned = False  # one stderr warning per process when the caller log cannot be written
_log_lock_busy = False  # after a busy callers.lock drop, later writes in this process do not wait


class QuietWindow(Exception):
    """The box-wide quiet window is open; no probe was sent."""

    def __init__(self, until, reason=""):
        self.until = until
        self.reason = reason
        super().__init__(quiet_text(until, reason))


class LockBusy(Exception):
    """Another caller held the host lock for longer than the wait limit."""


class HostLockIOError(Exception):
    """The host-lock state dir or files could not be used (permission or IO error)."""


class CurlExecError(Exception):
    """HOST_CURL_BIN or curl could not be executed."""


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


def curl_timeout():
    return _env_float("HOST_CURL_TIMEOUT_S", DEFAULT_CURL_TIMEOUT_S)


def _state_dir_lstat():
    """lstat the state dir. None if it is missing. Raises OSError if it is a symlink or not a directory."""
    d = state_dir()
    try:
        st = os.lstat(d)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(st.st_mode):
        raise OSError(f"{os.path.basename(d) or d} is a symlink")
    if not stat.S_ISDIR(st.st_mode):
        raise OSError(f"{os.path.basename(d) or d} is not a directory")
    return st


def _ensure_dir():
    """The state dir, created 0700 (and tightened to 0700 if it already exists).

    A symlink at the state dir path is refused (the target is not followed or chmod'd).
    HOST_LOCK_DIR still overrides the path, including in tests.
    """
    d = state_dir()
    st = _state_dir_lstat()
    if st is None:
        os.makedirs(d, mode=0o700, exist_ok=True)
        st = _state_dir_lstat()
        if st is None:
            raise OSError("host lock dir missing after create")
    with contextlib.suppress(PermissionError):
        os.chmod(d, 0o700)
    return d


def clock_text(ts):
    return datetime.fromtimestamp(ts).astimezone().strftime("%-I:%M %p %Z")


def quiet_text(until, reason=""):
    return f"QUIET: host quiet window until {clock_text(until)}" + (f" ({reason})" if reason else "")


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else 0.0


def _mark_state_unusable():
    global _state_unusable
    _state_unusable = True


def _drop_corrupt_quiet(st):
    """If quiet_set_at is more than SET_AT_SKEW_S ahead of now, clear the window, note the drop,
    warn once. Mutates st. A small clock step back is not treated as corrupt."""
    t = now()
    set_at = _num(st.get("quiet_set_at"))
    if set_at <= t + SET_AT_SKEW_S:
        return False
    st["corrupt_quiet_dropped"] = {
        "at": t,
        "quiet_set_at": set_at,
        "quiet_until": _num(st.get("quiet_until")),
        "quiet_reason": str(st.get("quiet_reason", ""))[:120],
    }
    for k in ("quiet_until", "quiet_set_at", "quiet_reason"):
        st.pop(k, None)
    print("host_lock: dropped quiet window; quiet_set_at is in the future", file=sys.stderr)
    return True


def _try_save(st):
    try:
        _save(st)
        return True
    except OSError as e:
        print(f"host_lock: could not write state ({type(e).__name__}: {e})", file=sys.stderr)
        _mark_state_unusable()
        return False


def _prove_writable(st):
    """Write the loaded state (atomic tmp plus rename). Raises HostLockIOError if that fails."""
    try:
        _save(st)
    except OSError as e:
        print(f"host_lock: could not write state ({type(e).__name__}: {e})", file=sys.stderr)
        _mark_state_unusable()
        raise HostLockIOError(f"host lock state unusable ({type(e).__name__}: {e})") from e


def _load():
    """Read state.json. A missing, corrupt, symlinked, or non-regular file is an empty dict.

    The state dir itself, if present, must be a real directory (a symlink is refused
    with HostLockIOError, the same fail-closed path as an unusable dir). state.json is
    opened O_RDONLY | O_NOFOLLOW after lstat, so a symlink is not followed.
    """
    try:
        dstat = _state_dir_lstat()
    except OSError as e:
        raise HostLockIOError(f"host lock state unusable ({type(e).__name__}: {e})") from e
    if dstat is None:
        return {}
    path = os.path.join(state_dir(), "state.json")
    try:
        info = _lstat_regular(path)
    except OSError as e:
        if "is a symlink" in str(e) or "is not a regular file" in str(e):
            return {}
        raise HostLockIOError(f"host lock state unusable ({type(e).__name__}: {e})") from e
    if info is None:
        return {}
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return {}
    except OSError as e:
        if e.errno == errno.ELOOP:
            return {}
        raise HostLockIOError(f"host lock state unusable ({type(e).__name__}: {e})") from e
    try:
        with os.fdopen(fd, "r") as f:
            st = json.load(f)
    except ValueError:
        return {}
    except OSError as e:
        raise HostLockIOError(f"host lock state unusable ({type(e).__name__}: {e})") from e
    if not isinstance(st, dict):
        return {}
    if _drop_corrupt_quiet(st):
        _try_save(st)
    return st


def _save(st):
    """Write state.json via a tmp file plus rename.

    A leftover state.json.tmp (file or symlink) is unlinked first (a symlink is
    removed, the target is not followed) and the tmp is created with
    O_CREAT | O_EXCL | O_NOFOLLOW. A directory at that path is left in place so the
    exclusive create fails the same way it does today. os.replace onto state.json
    replaces a symlink at that name and does not write through the target.
    """
    d = _ensure_dir()
    tmp = os.path.join(d, "state.json.tmp")
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(st, f, indent=1, sort_keys=True)
    os.replace(tmp, os.path.join(d, "state.json"))


def _clean_host(host):
    return str(host or "").strip().lower()[:253]


def refused_probes_last(host):
    """Epoch seconds when refused-path probes were last sent to host, or 0."""
    name = _clean_host(host)
    if not name:
        return 0.0
    try:
        st = _load()
    except HostLockIOError:
        return 0.0
    raw = st.get(REFUSED_PROBES_LAST_KEY)
    if not isinstance(raw, dict):
        return 0.0
    return _num(raw.get(name))


def refused_probes_capped(host, now_ts=None):
    """Last-sent epoch if refused probes were sent to host within the last 60 minutes, else 0."""
    last = refused_probes_last(host)
    t = now() if now_ts is None else float(now_ts)
    if last <= 0 or last > t + SET_AT_SKEW_S:
        return 0.0
    if t - last < REFUSED_PROBES_CAP_S:
        return last
    return 0.0


def note_refused_probes_sent(host, ts=None, wait=2.0):
    """Record that refused-path probes were sent to host. Uses _load/_save under the flock."""
    name = _clean_host(host)
    if not name:
        return
    t = now() if ts is None else float(ts)
    try:
        with _locked(wait):
            st = _load()
            raw = st.get(REFUSED_PROBES_LAST_KEY)
            last = dict(raw) if isinstance(raw, dict) else {}
            last[name] = t
            st[REFUSED_PROBES_LAST_KEY] = last
            _save(st)
    except (LockBusy, HostLockIOError, OSError) as e:
        print(f"host_lock: could not record refused-probes time ({type(e).__name__}: {e})",
              file=sys.stderr)



def quiet_until(st=None):
    """Epoch end of the open window, or 0. Never trusted past set_at + cap, nor past now + cap.
    A set_at more than SET_AT_SKEW_S ahead of now (hand edit, corrupt file, or a large clock
    jump back) is dropped as corrupt. A few seconds of clock skew is kept."""
    st = _load() if st is None else st
    if _drop_corrupt_quiet(st):
        return 0.0
    t = now()
    until = _num(st.get("quiet_until"))
    set_at = _num(st.get("quiet_set_at"))
    until = min(until, set_at + QUIET_WINDOW_CAP_S, t + QUIET_WINDOW_CAP_S)
    return until if until > t else 0.0


def quiet_message(st=None):
    """'QUIET: ...' while the window is open, else ''. Reads without the lock (a cheap pre-check)."""
    st = _load() if st is None else st
    until = quiet_until(st)
    return quiet_text(until, str(st.get("quiet_reason", ""))[:120]) if until else ""


def in_group(host):
    """True when host is in HOSTS. This only sets the log's group field; it does not
    refuse or skip the lock for any other host."""
    return (host or "").lower().rstrip(".") in HOSTS


_BAD_TAG_CHARS = re.compile(r"[^A-Za-z0-9._:-]")


def clean_tag(tag):
    """HOST_LOCK_CALLER made safe to log: only letters, digits and . _ : -, at most TAG_MAX
    characters. Every other character (quote, space, newline, ...) becomes _."""
    return _BAD_TAG_CHARS.sub("_", str(tag or ""))[:TAG_MAX]


def _printable(v, limit):
    """v as text: printable ASCII only (anything else becomes ?), cut to limit characters."""
    return "".join(c if " " <= c <= "~" else "?" for c in str(v or ""))[:limit]


def clean_path(path):
    """The URL path for the log: no query string, no fragment, no ;params, printable ASCII,
    PATH_MAX characters. ;params are stripped per path segment, so /a;x=1/b/c logs as /a/b/c."""
    raw = str(path or "").split("#", 1)[0].split("?", 1)[0]
    raw = "/".join(seg.split(";", 1)[0] for seg in raw.split("/"))
    return _printable(raw, PATH_MAX)


def _parent_name(ppid):
    """Parent process name from /proc/<ppid>/comm. ppid comes from getppid(), not a
    state-dir or caller-controlled path, so a plain open of that procfs file is safe."""
    try:
        with open(f"/proc/{ppid}/comm", encoding="utf-8", errors="replace") as f:
            return clean_tag(f.read().strip())
    except OSError:
        return ""


def caller_info(tag=None):
    """Caller fields for one log line. tag defaults to HOST_LOCK_CALLER when omitted."""
    argv0 = sys.argv[0] if sys.argv and sys.argv[0] else ""
    script = os.path.realpath(argv0) if argv0 and os.path.exists(argv0) else argv0
    ppid = os.getppid()
    if tag is None:
        tag = os.environ.get("HOST_LOCK_CALLER")
    return {"script": _printable(script, PATH_MAX), "pid": os.getpid(), "ppid": ppid,
            "parent": _parent_name(ppid), "tag": clean_tag(tag)}


def pacific_text(ts):
    """ts as ISO text with its Pacific time offset (the local zone when tz data is missing)."""
    try:
        return datetime.fromtimestamp(ts, tz=ZoneInfo("America/Los_Angeles")).isoformat(timespec="seconds")
    except (ZoneInfoNotFoundError, OSError, ValueError, OverflowError):
        return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _lstat_regular(path):
    """lstat path. None if it is missing. Raises OSError if it is a symlink or not a regular file."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(st.st_mode):
        raise OSError(f"{os.path.basename(path)} is a symlink")
    if not stat.S_ISREG(st.st_mode):
        raise OSError(f"{os.path.basename(path)} is not a regular file")
    return st


def _repair_unwritable(path, st):
    """If st is a regular file we own that lacks owner read+write, chmod it to 0600.

    This repairs a leftover 0400, 0200 or 0000 lock, callers.lock or callers.jsonl that a
    later O_RDWR or O_WRONLY open would otherwise refuse. O_RDONLY cannot open 0200 or 0000,
    and os.chmod(..., follow_symlinks=False) is not implemented on this Linux, so the repair
    opens O_PATH | O_NOFOLLOW (no follow, no read/write needed), checks fstat is still a
    regular file we own, and chmods /proc/self/fd/<fd> (the already-opened inode). A symlink
    is already refused by _lstat_regular; O_NOFOLLOW plus the fstat check are the second
    guard, and chmod of a symlink O_PATH fd fails without changing the target.
    """
    if st is None or st.st_uid != os.geteuid():
        return
    if (st.st_mode & 0o600) == 0o600:
        return
    fd = os.open(path, os.O_PATH | os.O_NOFOLLOW)
    try:
        cur = os.fstat(fd)
        if cur.st_uid != os.geteuid() or not stat.S_ISREG(cur.st_mode):
            raise OSError(f"{os.path.basename(path)} is not a regular file")
        os.chmod(f"/proc/self/fd/{fd}", 0o600)
    finally:
        os.close(fd)


def _open_private(path, flags, mode=0o600):
    """Open path with flags | O_CREAT | O_NOFOLLOW, created mode 0600, fchmod 0600 after open.

    The probe lock file (lock), callers.lock and callers.jsonl all use this, so the three
    host-lock files follow one rule: a symlink is refused (lstat plus O_NOFOLLOW), a leftover
    regular file we own that lacks owner read+write is repaired first, and the resulting fd
    is mode 0600. The caller must close the fd.
    """
    st = _lstat_regular(path)
    _repair_unwritable(path, st)
    fd = os.open(path, flags | os.O_CREAT | os.O_NOFOLLOW, mode)
    try:
        with contextlib.suppress(PermissionError):
            os.fchmod(fd, 0o600)
        return fd
    except BaseException:
        os.close(fd)
        raise


def _append_log_line(data):
    """Append bytes (one whole line) to callers.jsonl: log flock, rotate past the cap, then a single
    O_APPEND | O_NOFOLLOW write. Raises OSError on any problem. callers.lock and callers.jsonl
    share _open_private: a symlink is refused (the line is dropped, the target is not followed
    or chmod'd), an existing regular file we own that lacks owner read+write is repaired to
    0600, and a new or existing file is fchmod 0600 after open. After the first busy callers.lock drop in
    this process, later writes skip the lock wait and try once with LOCK_NB. A successful
    acquire clears that busy flag. os.replace onto callers.jsonl.1 replaces a symlink
    at that name and does not write through the target."""
    global _log_lock_busy
    d = _ensure_dir()
    path = os.path.join(d, CALLER_LOG_NAME)
    lock_fd = _open_private(os.path.join(d, "callers.lock"), os.O_RDWR)
    try:
        wait = 0.0 if _log_lock_busy else CALLER_LOG_LOCK_WAIT_S
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                _log_lock_busy = False
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    _log_lock_busy = True
                    raise OSError("caller log lock busy") from None
                time.sleep(0.01)
        try:
            st = _lstat_regular(path)
            size = 0 if st is None else st.st_size
            if size + len(data) > CALLER_LOG_MAX_BYTES:
                os.replace(path, path + ".1")
            fd = _open_private(path, os.O_WRONLY | os.O_APPEND)
            try:
                if os.write(fd, data) != len(data):
                    raise OSError("short write to the caller log")
            finally:
                os.close(fd)
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
    finally:
        os.close(lock_fd)


def log_event(host, path, outcome, reason="", status=None, headers=None, ts=None, tag=None):
    """Append one caller-log line. Never raises and never changes a probe: any failure is one
    stderr warning per process. Only the named fields are logged; headers are read for
    copper-block-reason and Retry-After only, and path loses its query string, fragment and ;params.
    tag is the caller tag to log; when omitted, HOST_LOCK_CALLER is read (the checker passes
    its tag explicitly so it does not have to set the process environment)."""
    global _log_warned
    try:
        t = now() if ts is None else ts
        h = _lower(headers)
        rec = {"ts": pacific_text(t), "epoch": round(t, 3), "caller": caller_info(tag=tag),
               "host": _printable(host, 100), "group": in_group(host), "path": clean_path(path),
               "outcome": outcome, "reason": reason,
               "status": status if isinstance(status, int) and not isinstance(status, bool) else None}
        if h.get("copper-block-reason"):
            rec["copper_block_reason"] = _printable(h["copper-block-reason"], 80)
        if h.get("retry-after"):
            rec["retry_after"] = _printable(h["retry-after"], 80)
        _append_log_line((json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii"))
    except Exception as e:  # noqa: BLE001  logging must never break a probe
        if not _log_warned:
            _log_warned = True
            print(f"host_lock: could not write caller log ({type(e).__name__}: {e})", file=sys.stderr)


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
def _locked(wait=None):
    d = _ensure_dir()
    wait = lock_wait() if wait is None else wait
    deadline = time.monotonic() + wait
    fd = _open_private(os.path.join(d, "lock"), os.O_RDWR)
    with os.fdopen(fd, "r+") as fh:
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise LockBusy(f"host lock busy for over {wait:g} s; no probe sent") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _run_probe(host, fn, wait):
    """Run fn() under the box-wide lock and return its result.

    fn returns a tuple whose first two items are (status or None, headers dict). Raises
    QuietWindow (nothing sent) while the window is open, LockBusy if the lock is not free within
    `wait` seconds (default HOST_LOCK_WAIT_S, 120), or HostLockIOError if the state dir cannot be
    used. Before sending, the loaded state is written back (atomic tmp file plus rename) so a
    fresh process fails closed when the state cannot be written. A probe that already ran is still
    returned if only the later state write fails. After a failed save, later probes in this
    process raise HostLockIOError and send nothing.
    """
    if _state_unusable:
        raise HostLockIOError(
            "host lock state unusable (earlier save failed; no more probes this run)")
    try:
        with _locked(wait):
            st = _load()
            until = quiet_until(st)
            if until:
                raise QuietWindow(until, str(st.get("quiet_reason", ""))[:120])
            wait = _num(st.get("last_probe_end")) + min_gap() - now()
            if wait > 0:
                sleep(min(wait, min_gap()))
            _prove_writable(st)
            try:
                out = fn()
            finally:
                st["last_probe_end"] = now()
                _try_save(st)
            try:
                note_response(st, host, out[0], out[1])
                st["last_probe_end"] = now()
                _save(st)
            except OSError as e:
                print(f"host_lock: could not write state ({type(e).__name__}: {e})", file=sys.stderr)
                _mark_state_unusable()
            return out
    except (QuietWindow, LockBusy, HostLockIOError, CurlExecError):
        raise
    except OSError as e:
        raise HostLockIOError(f"host lock state unusable ({type(e).__name__}: {e})") from e


def run_probe(host, fn, wait=None, path="", tag=None):
    """Run fn() under the box-wide lock (see _run_probe) and write one caller-log line for the
    event: sent, or skipped with reason quiet, busy, io or exec. `path` is only for the log (its
    query string, fragment and ;params per path segment are dropped). `wait` bounds the lock wait in seconds: callers that
    must not stall pass a shorter one (default HOST_LOCK_WAIT_S, 120). `tag` is the caller tag
    to log; when omitted, HOST_LOCK_CALLER is read."""
    sent_at = []

    def timed():
        sent_at.append(now())
        return fn()
    try:
        out = _run_probe(host, timed, wait)
    except QuietWindow:
        log_event(host, path, "skipped", "quiet", tag=tag)
        raise
    except LockBusy:
        log_event(host, path, "skipped", "busy", tag=tag)
        raise
    except HostLockIOError:
        log_event(host, path, "skipped", "io", tag=tag)
        raise
    except CurlExecError:
        log_event(host, path, "skipped", "exec", tag=tag)
        raise
    log_event(host, path, "sent", status=out[0], headers=out[1], ts=sent_at[0] if sent_at else None, tag=tag)
    return out


def _url_host(args):
    for a in args:
        if a.startswith(("http://", "https://")):
            return urlparse(a).hostname or ""
    return ""


def _url_path(args):
    for a in args:
        if a.startswith(("http://", "https://")):
            return urlsplit(a).path or "/"
    return ""


def _parse_header_file(path):
    """(last status or None, headers of the last response block).

    path is the mkstemp file curl_main just created (O_EXCL, mode 0600) in the
    process temp dir, not a host-lock state path, so a plain open is safe.
    """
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


_SHORT_D = re.compile(r"^-[A-Za-z0-9#:]*D")  # a short option cluster holding D: -D, -sSD, -D/tmp/x
_SHORT_M = re.compile(r"^-[A-Za-z0-9#:]*m")  # same for -m (max time): -m 5, -sm5


def _short_cluster(a):
    return a.startswith("-") and not a.startswith("--") and len(a) > 1


def _has_dump_header(args):
    return any(a == "--dump-header" or a.startswith("--dump-header=")
               or (_short_cluster(a) and _SHORT_D.match(a)) for a in args)


def _has_max_time(args):
    return any(a == "--max-time" or a.startswith("--max-time=")
               or (_short_cluster(a) and _SHORT_M.match(a)) for a in args)


def _record_event(key, entry):
    with contextlib.suppress(LockBusy, OSError, HostLockIOError), _locked(5.0):
        st = _load()
        st[key] = entry
        _save(st)


def _take_lock_wait(args):
    """(wait seconds or None, remaining args), or None when --lock-wait is given but not a number
    of seconds (finite, 0 or more). Only a leading --lock-wait N or --lock-wait=N is ours."""
    if args[:1] == ["--lock-wait"]:
        raw, rest = (args[1] if len(args) > 1 else ""), args[2:]
    elif args and args[0].startswith("--lock-wait="):
        raw, rest = args[0].split("=", 1)[1], args[1:]
    else:
        return None, args
    try:
        v = float(raw)
    except ValueError:
        return None
    return (v, rest) if math.isfinite(v) and v >= 0 else None


def curl_main(args):
    taken = _take_lock_wait(args)
    if taken is None:
        print("host_curl: --lock-wait needs a number of seconds (0 or more)", file=sys.stderr)
        return 2
    lock_wait_s, args = taken
    if _has_dump_header(args):
        print("host_curl: do not pass -D/--dump-header (alone or in a cluster); host_curl adds its own",
              file=sys.stderr)
        return 2
    host = _url_host(args)
    if not host:
        print("host_curl: no http(s) URL in the curl arguments", file=sys.stderr)
        return 2
    curl = os.environ.get("HOST_CURL_BIN") or shutil.which("curl")
    if not curl:
        print("host_curl: curl not found", file=sys.stderr)
        return EXIT_CURL_EXEC
    if not _has_max_time(args):
        args = [*args, "--max-time", str(DEFAULT_CURL_MAX_TIME_S)]
    # mkstemp uses O_CREAT | O_EXCL in the process temp dir (not the host-lock state dir).
    fd, hdr = tempfile.mkstemp(prefix="host-curl-")
    os.close(fd)
    timed_out = []
    try:
        def fn():
            try:
                rc = subprocess.run([curl, *args, "-D", hdr], timeout=curl_timeout()).returncode
            except subprocess.TimeoutExpired:  # run() has killed curl; the lock is released on return
                timed_out.append(1)
                return None, {}, EXIT_CURL_TIMEOUT
            except OSError as e:
                raise CurlExecError(f"could not execute curl ({type(e).__name__}: {e})") from e
            status, headers = _parse_header_file(hdr)
            return status, headers, rc

        try:
            status, headers, rc = run_probe(host, fn, wait=lock_wait_s, path=_url_path(args))
        except QuietWindow as q:
            print(f"host_curl: {q}; no request sent", file=sys.stderr)
            return EXIT_QUIET
        except LockBusy as e:
            print(f"host_curl: {e}", file=sys.stderr)
            return EXIT_LOCK_BUSY
        except CurlExecError as e:
            print(f"host_curl: {e}", file=sys.stderr)
            return EXIT_CURL_EXEC
        except HostLockIOError as e:
            print(f"host_curl: {e}", file=sys.stderr)
            return EXIT_LOCK_IO
        if timed_out:
            _record_event("last_curl_timeout", {"at": now(), "host": host, "timeout_s": curl_timeout()})
            print(f"host_curl: curl to {host} ran past {curl_timeout():g} s and was killed", file=sys.stderr)
            return EXIT_CURL_TIMEOUT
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
        try:
            st = _load()
            print(quiet_message(st) or "no quiet window open")
            print(f"longest Retry-After seen: {_num(st.get('longest_retry_after_s')):.0f} s")
            for k in ("last_host_block", "last_app_429"):
                e = st.get(k)
                if isinstance(e, dict):
                    print(f"{k}: {e.get('host')} at {clock_text(_num(e.get('at')))}")
            return 0
        except (HostLockIOError, OSError) as e:
            print(f"host_lock: cannot read status ({type(e).__name__}: {e})", file=sys.stderr)
            return EXIT_LOCK_IO
    print("usage: host_lock.py curl [--lock-wait SECONDS] <curl args...> | host_lock.py status", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
