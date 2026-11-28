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
the flock still works. state.json is read with lstat plus O_RDONLY | O_NOFOLLOW | O_NONBLOCK. A symlink, FIFO
or other non-regular file at state.json fails closed like the lock: StateNotRegularError (a
HostLockIOError), no probe is sent and the wrapper exits 113. The target is not followed and a
FIFO open never blocks. Corrupt JSON is still read as an empty state, plus a state_corrupt_at
marker that caps refused-path probes for 60 minutes. state.json.tmp is unlinked if it
already exists (a leftover symlink is removed, not followed) and then created with
O_CREAT | O_EXCL | O_NOFOLLOW. os.replace onto state.json replaces a symlink at that name and
does not write through the target. A symlink at the state dir path is refused (the target is
not followed or chmod'd) and no probe is sent (HostLockIOError; the wrapper exits 113).
The state dir is opened O_DIRECTORY | O_NOFOLLOW once per read or write: the 0700 tighten is
an fchmod on that fd (never a path chmod that could follow a swapped-in symlink), and the
state.json and state.json.tmp opens, the unlink and the rename all go through dir_fd, so a dir
swapped for a symlink after the lstat cannot make state.json land outside it.
HOST_LOCK_DIR still overrides the path, including in tests. state.json may also hold
refused_probes_last, a per-host epoch of the last refused-path probe send. reserve_refused_probes
checks the 60 minute cap and records the send in ONE host-lock hold, BEFORE any refused-path
probe goes out, so a crash mid-send still counts. The cap fails closed: an absent state.json (first
run) is not capped, but a corrupt or unreadable state, a bad per-host value, or a time past
now + cap is capped (the bad value is rewritten to now, so the cap clears 60 minutes later). A
number too big for a float (10**400) or at or past 1e300 is corrupt like NaN: it never raises. A bad
quiet_until or quiet_set_at is dropped like a quiet_set_at in the future. A reservation that cannot be
released is written to refused-release-pending.json under refused-release-pending.lock (a lock of
its own, because the probe lock is what was busy); reserve takes the same lock to apply and delete the
file. A directory at that name is an unusable pending path: reserve and check fail closed and say so (never
"last sent"; see STATE_HELP). Each
host keeps its own entry; recording one host never drops another. A symlink at callers.lock or callers.jsonl only drops the log line (the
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
STATE_CORRUPT_KEY = "state_corrupt_at"  # {"at": epoch, "problem": text}: caps refused probes for 60 min
RELEASE_PENDING_NAME = "refused-release-pending.json"  # {host: {"at", "prev"}}: a release the lock blocked
PENDING_LOCK_NAME = "refused-release-pending.lock"  # flock around every read-modify-write of the pending file
PENDING_LOCK_WAIT_S = 5.0  # the pending lock is held for microseconds; this is only a bound
NUM_LIMIT = 1e300  # a state number at or past this (or that will not convert to a finite float) is corrupt
STATE_HELP = "see docs/deploy-dreamhost.md, Clearing an unusable host-lock state"
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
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


class NotRegularFile(OSError):
    """A host-lock path is a symlink or not a regular file (or, for the state dir, not a
    directory). Typed so callers test the type, never the message text."""


class PendingPathUnusable(NotRegularFile):
    """The release-pending path holds a directory, so no pending release can be written there.
    Typed (an OSError) so release_refused_probes keeps the reservation and says why."""


class StateNotRegularError(HostLockIOError):
    """state.json is a symlink, FIFO or other non-regular file. Fails closed like the lock."""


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
        raise NotRegularFile(f"{os.path.basename(d) or d} is a symlink")
    if not stat.S_ISDIR(st.st_mode):
        raise NotRegularFile(f"{os.path.basename(d) or d} is not a directory")
    return st


def _open_dir_fd(d):
    """Open the state dir O_DIRECTORY | O_NOFOLLOW. A symlink swapped in after the lstat fails
    (ELOOP or ENOTDIR) with NotRegularFile; the target is never opened."""
    try:
        return os.open(d, _DIR_FLAGS)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENOTDIR):
            raise NotRegularFile(f"{os.path.basename(d) or d} is a symlink or not a directory") from e
        raise


def _ensure_dir_fd():
    """An O_DIRECTORY | O_NOFOLLOW fd on the state dir, created 0700 and tightened to 0700 with
    fchmod on that fd (a path chmod would follow a symlink swapped in after the lstat).

    A symlink at the state dir path is refused (the target is not followed or chmod'd).
    HOST_LOCK_DIR still overrides the path, including in tests. The caller must close the fd.
    """
    d = state_dir()
    st = _state_dir_lstat()
    if st is None:
        os.makedirs(d, mode=0o700, exist_ok=True)
        st = _state_dir_lstat()
        if st is None:
            raise OSError("host lock dir missing after create")
    fd = _open_dir_fd(d)
    try:
        with contextlib.suppress(PermissionError):
            os.fchmod(fd, 0o700)
    except BaseException:
        os.close(fd)
        raise
    return fd


def _ensure_dir():
    """The state dir path, after _ensure_dir_fd checked, created and tightened it."""
    os.close(_ensure_dir_fd())
    return state_dir()


def clock_text(ts):
    """ts as local clock text. Never raises: an out-of-range, non-finite or non-number value
    (a corrupt state field) is shown as "invalid time" instead of crashing the caller."""
    try:
        return datetime.fromtimestamp(ts).astimezone().strftime("%-I:%M %p %Z")
    except (ValueError, OverflowError, OSError, TypeError):
        return "invalid time"


def quiet_text(until, reason=""):
    return f"QUIET: host quiet window until {clock_text(until)}" + (f" ({reason})" if reason else "")


def _plausible_num(v):
    """v as a float when it is a real number (not a bool) that converts to a finite float below
    NUM_LIMIT in absolute value, else None. A huge int such as 10**400 makes float() (and
    math.isfinite) raise OverflowError, so the conversion is the test, never a bare isfinite(v)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        f = float(v)
    except (OverflowError, ValueError, TypeError):
        return None
    return f if math.isfinite(f) and abs(f) < NUM_LIMIT else None


def _num(v):
    f = _plausible_num(v)
    return 0.0 if f is None else f


def _mark_state_unusable():
    global _state_unusable
    _state_unusable = True


def _drop_corrupt_quiet(st):
    """If quiet_set_at is more than SET_AT_SKEW_S ahead of now, clear the window, note the drop,
    warn once. Mutates st. A small clock step back is not treated as corrupt."""
    t = now()
    set_at = _num(st.get("quiet_set_at"))
    unusable = [k for k in ("quiet_until", "quiet_set_at") if k in st and _plausible_num(st[k]) is None]
    if not unusable and set_at <= t + SET_AT_SKEW_S:
        return False
    st["corrupt_quiet_dropped"] = {
        "at": t,
        "quiet_set_at": set_at,
        "quiet_until": _num(st.get("quiet_until")),
        "quiet_reason": str(st.get("quiet_reason", ""))[:120],
    }
    for k in ("quiet_until", "quiet_set_at", "quiet_reason"):
        st.pop(k, None)
    why = (f"{' and '.join(unusable)} is not a usable number" if unusable
           else "quiet_set_at is in the future")
    print(f"host_lock: dropped quiet window; {why}", file=sys.stderr)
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


def _unusable(e):
    return HostLockIOError(f"host lock state unusable ({type(e).__name__}: {e})")


def _read_state():
    """(state dict, problem). problem is None for an absent state dir or state.json (first run)
    or a valid JSON object, else "corrupt JSON" or "not a JSON object" (with an empty dict).

    Fails closed with HostLockIOError when the state dir is a symlink or not a directory, and
    with StateNotRegularError when state.json is a symlink, FIFO or other non-regular file (the
    same rule as the lock). The dir is opened O_DIRECTORY | O_NOFOLLOW and state.json is lstat'd
    and opened through that dir_fd with O_RDONLY | O_NOFOLLOW | O_NONBLOCK, then fstat'd, so a
    swap after the lstat is caught and a FIFO open never blocks.
    """
    try:
        if _state_dir_lstat() is None:
            return {}, None
        dfd = _open_dir_fd(state_dir())
    except FileNotFoundError:
        return {}, None
    except OSError as e:
        raise _unusable(e) from e
    try:
        try:
            info = os.stat("state.json", dir_fd=dfd, follow_symlinks=False)
        except FileNotFoundError:
            return {}, None
        except OSError as e:
            raise _unusable(e) from e
        if not stat.S_ISREG(info.st_mode):
            kind = "a symlink" if stat.S_ISLNK(info.st_mode) else "not a regular file"
            raise StateNotRegularError(f"host lock state unusable (state.json is {kind}; {STATE_HELP})")
        try:
            fd = os.open("state.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                         dir_fd=dfd)
        except FileNotFoundError:
            return {}, None
        except OSError as e:
            if e.errno == errno.ELOOP:
                raise StateNotRegularError(f"host lock state unusable (state.json is a symlink; {STATE_HELP})") from e
            raise _unusable(e) from e
    finally:
        os.close(dfd)
    try:
        with os.fdopen(fd, "r") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise StateNotRegularError(f"host lock state unusable (state.json is not a regular file; {STATE_HELP})")
            st = json.load(f)
    except ValueError:
        return {}, "corrupt JSON"
    except OSError as e:
        raise _unusable(e) from e
    if not isinstance(st, dict):
        return {}, "not a JSON object"
    return st, None


def _load():
    """Read state.json (see _read_state). An absent file is an empty dict. Corrupt JSON is an
    empty dict plus a state_corrupt_at marker, so the next save keeps a record that refused-path
    probes must stay capped for 60 minutes. A symlinked or non-regular state.json, or an
    unusable dir, raises HostLockIOError (fail closed)."""
    st, problem = _read_state()
    if problem:
        print(f"host_lock: state.json is unreadable ({problem}); starting empty, refused probes capped",
              file=sys.stderr)
        return {STATE_CORRUPT_KEY: {"at": now(), "problem": problem}}
    if _drop_corrupt_quiet(st):
        _try_save(st)
    return st


def _save(st):
    """Write state.json via a tmp file plus rename, all through an O_DIRECTORY | O_NOFOLLOW
    fd on the state dir (dir_fd), so a dir swapped for a symlink cannot redirect the write.

    A leftover state.json.tmp (file or symlink) is unlinked first (a symlink is
    removed, the target is not followed) and the tmp is created with
    O_CREAT | O_EXCL | O_NOFOLLOW. A directory at that path is left in place so the
    exclusive create fails the same way it does today. os.replace onto state.json
    replaces a symlink at that name and does not write through the target.
    """
    dfd = _ensure_dir_fd()
    try:
        try:
            os.unlink("state.json.tmp", dir_fd=dfd)
        except FileNotFoundError:
            pass
        fd = os.open("state.json.tmp", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=dfd)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(st, f, indent=1, sort_keys=True)
        os.replace("state.json.tmp", "state.json", src_dir_fd=dfd, dst_dir_fd=dfd)
    finally:
        os.close(dfd)


def _clean_host(host):
    return str(host or "").strip().lower()[:253]


def refused_probes_last(host):
    """Epoch seconds when refused-path probes were last recorded for host, or 0. Read only;
    for display. The cap decision is refused_probes_check or reserve_refused_probes."""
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


def refused_cap_text(last):
    """SKIPPED reason for a host whose refused probes ran within the cap."""
    return (f"skipped; last sent at {clock_text(last)}, "
            f"next after {clock_text(last + REFUSED_PROBES_CAP_S)}")


def _finite_epoch(v):
    """A plausible epoch: a real finite number above 0 and below NUM_LIMIT. NaN, inf, negative,
    0, bool, non-numbers and ints too big for a float (10**400) are corrupt. The caller also rejects values past now + cap, BEFORE any of
    them is formatted (clock_text of 1e12 or 1e308 would raise)."""
    f = _plausible_num(v)
    return f is not None and f > 0


def _refused_decision(st, name, t):
    """(capped, reason, repair) for host name at time t. Fails closed.

    Not capped only when there is no corrupt marker in the window and the host has no entry
    (first run) or its entry is 60 minutes old or more. A last send from t - cap up to t + cap
    (a clock step back) is capped. A corrupt marker within the window, a refused_probes_last
    that is not an object, a host value that is not a finite positive number, or a value past
    t + cap is capped as corrupt; repair is then "host" (rewrite this host to t) or "all"
    (reset the map and mark the state corrupt at t) so the cap clears 60 minutes later.
    """
    cap = REFUSED_PROBES_CAP_S
    if STATE_CORRUPT_KEY in st:
        mark = st[STATE_CORRUPT_KEY]
        at = mark.get("at") if isinstance(mark, dict) else None
        if not _finite_epoch(at) or at > t + cap:  # checked before any clock_text(at)
            return True, "skipped; host lock state marker is corrupt, refused probes fail closed", "all"
        if t - at < cap:
            problem = _printable(mark.get("problem"), 60) or "corrupt"
            return True, (f"skipped; host lock state was corrupt ({problem}) at {clock_text(at)}, "
                          f"refused probes capped until {clock_text(at + cap)}"), "keep"
    raw = st.get(REFUSED_PROBES_LAST_KEY)
    if raw is None:
        return False, "", ""
    if not isinstance(raw, dict):
        return True, "skipped; refused_probes_last in host lock state is corrupt, refused probes fail closed", "all"
    if name not in raw:
        return False, "", ""
    last = raw[name]
    if not _finite_epoch(last):
        return True, (f"skipped; refused probes time for {name} is corrupt, refused probes fail closed "
                      f"(rewritten to now)"), "host"
    if last > t + cap:  # never formatted: 1e12 or 1e308 would make clock_text raise
        return True, (f"skipped; refused probes time for {name} is far in the future, "
                      f"treated as corrupt (rewritten to now)"), "host"
    if t - last < cap:
        return True, refused_cap_text(last), ""
    return False, "", ""


def _read_release_pending(dfd):
    """{host: {"at", "prev"}} from the release-pending file, read through dir_fd with lstat plus
    O_NOFOLLOW | O_NONBLOCK. Anything odd (missing, symlink, FIFO, bad JSON) is {}: the
    reservation then simply stays in place, which is the fail-closed side."""
    try:
        info = os.stat(RELEASE_PENDING_NAME, dir_fd=dfd, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            return {}
        fd = os.open(RELEASE_PENDING_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                     dir_fd=dfd)
        with os.fdopen(fd, "r") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return {}
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _pending_path_exists(dfd):
    try:
        os.stat(RELEASE_PENDING_NAME, dir_fd=dfd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _pending_path_problem(dfd):
    """Text naming an unusable pending path (a directory at refused-release-pending.json), else "".
    A directory cannot be replaced by os.replace and is never read, so the reservation it was
    meant to undo would be reported as a send; callers fail closed on it instead."""
    try:
        info = os.stat(RELEASE_PENDING_NAME, dir_fd=dfd, follow_symlinks=False)
    except OSError:
        return ""
    if stat.S_ISDIR(info.st_mode):
        return f"{RELEASE_PENDING_NAME} is a directory, an unusable pending path; {STATE_HELP}"
    return ""


@contextlib.contextmanager
def _pending_locked(wait=None):
    """Exclusive flock on refused-release-pending.lock around a read-modify-write of the pending
    file. It is NOT the probe lock: a release lands in the pending file because the probe lock
    stayed busy, so recording it cannot wait for that lock. Lock order is always the probe lock
    first (when held), then this one; this lock is held for microseconds."""
    d = _ensure_dir()
    wait = PENDING_LOCK_WAIT_S if wait is None else wait
    try:
        fd = _open_private(os.path.join(d, PENDING_LOCK_NAME), os.O_RDWR)
    except NotRegularFile as e:
        raise NotRegularFile(f"{e}; {STATE_HELP}") from e
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise LockBusy(f"refused-release pending lock busy for over {wait:g} s") from None
                time.sleep(0.01)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _note_release_pending(res):
    """Record a reservation that could not be released (the host lock stayed busy, or the
    state could not be saved): read, add this host, write a tmp file created O_EXCL through
    dir_fd, rename it over the pending file, all under the pending lock so two concurrent failed
    releases cannot lose an entry. The next reserve applies it under the host lock. A directory
    at the pending name raises PendingPathUnusable (nothing is written)."""
    with _pending_locked():
        dfd = _ensure_dir_fd()
        tmp = f"{RELEASE_PENDING_NAME}.{os.getpid()}.tmp"
        try:
            problem = _pending_path_problem(dfd)
            if problem:
                raise PendingPathUnusable(problem)
            pending = _read_release_pending(dfd)
            pending[res.host] = {"at": res.at, "prev": res.prev}
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp, dir_fd=dfd)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600,
                         dir_fd=dfd)
            with os.fdopen(fd, "w") as f:
                json.dump(pending, f, sort_keys=True)
            os.replace(tmp, RELEASE_PENDING_NAME, src_dir_fd=dfd, dst_dir_fd=dfd)
        finally:
            os.close(dfd)


def _apply_release_pending(st, pending):
    """Undo, in st, each pending reservation whose time still matches (nothing was sent for
    it). Returns the hosts it undid. A stale entry (another send since) is just dropped."""
    raw = st.get(REFUSED_PROBES_LAST_KEY)
    if not isinstance(raw, dict) or not pending:
        return []
    last, undone = dict(raw), []
    for host, entry in pending.items():
        if not isinstance(entry, dict) or host not in last or last[host] != entry.get("at"):
            continue
        prev = entry.get("prev")
        if prev is None:
            last.pop(host)
        else:
            last[host] = prev
        undone.append(host)
    if undone:
        st[REFUSED_PROBES_LAST_KEY] = last
    return undone


def _pending_in_dir():
    """(release-pending map, unusable-path text). The map is {} when the state dir is missing or
    unusable; the text is non-empty when a directory sits at the pending name."""
    try:
        if _state_dir_lstat() is None:
            return {}, ""
        dfd = _open_dir_fd(state_dir())
    except OSError:
        return {}, ""
    try:
        return _read_release_pending(dfd), _pending_path_problem(dfd)
    finally:
        os.close(dfd)


def refused_probes_check(host, now_ts=None):
    """(capped, reason) without the lock and without writing. Fails closed: an unusable state
    is capped. Use reserve_refused_probes before a real send."""
    name = _clean_host(host)
    if not name:
        return True, "skipped; no host to check refused probes for"
    t = now() if now_ts is None else float(now_ts)
    try:
        st = _load()
    except HostLockIOError as e:
        return True, f"skipped; {e}, refused probes fail closed"
    pending, problem = _pending_in_dir()
    if problem:  # never "last sent": the reservation this path should undo was not a send
        return True, f"skipped; host lock state unusable ({problem}), refused probes fail closed"
    _apply_release_pending(st, pending)  # in memory only: what the next reserve will see
    capped, reason, _repair = _refused_decision(st, name, t)
    return capped, reason


class Reservation:
    """Result of reserve_refused_probes: ok, reason (when not ok), at and prev (when ok)."""

    def __init__(self, ok, reason="", at=0.0, prev=None, host=""):
        self.ok, self.reason, self.at, self.prev, self.host = ok, reason, at, prev, host

    def __bool__(self):
        return self.ok


def reserve_refused_probes(host, wait=2.0):
    """Check the 60 minute cap and record a send for host in ONE host-lock hold, BEFORE any
    refused-path probe goes out. A crash mid-send therefore still counts toward the cap.

    Returns Reservation(ok=True) when the caller may send, else Reservation(ok=False, reason)
    and nothing may be sent: capped, corrupt or unreadable state, busy lock, or a failed save.
    Only this host's entry is written; other hosts keep theirs.
    """
    name = _clean_host(host)
    if not name:
        return Reservation(False, "skipped; no host to record refused probes for")
    try:
        with _locked(wait):
            t = now()
            st = _load()
            dfd = _ensure_dir_fd()
            try:
                problem = _pending_path_problem(dfd)
                if problem:  # fail closed, and never report the kept reservation as a send
                    raise HostLockIOError(f"host lock state unusable ({problem})")
                if _pending_path_exists(dfd):
                    with _pending_locked():  # a failed release may be adding an entry right now
                        pending = _read_release_pending(dfd)
                        if pending:  # releases a busy lock blocked last run: nothing was sent for them
                            undone = _apply_release_pending(st, pending)
                            _save(st)
                            with contextlib.suppress(FileNotFoundError):
                                os.unlink(RELEASE_PENDING_NAME, dir_fd=dfd)
                            if undone:
                                print(f"host_lock: undid refused-probes reservation not released last run: "
                                      f"{', '.join(sorted(undone))}", file=sys.stderr)
            finally:
                os.close(dfd)
            capped, reason, repair = _refused_decision(st, name, t)
            raw = st.get(REFUSED_PROBES_LAST_KEY)
            last = dict(raw) if isinstance(raw, dict) else {}
            if capped:
                if repair:  # "keep" only persists the corrupt marker _load just set
                    if repair == "all":
                        last = {}
                        st[STATE_CORRUPT_KEY] = {"at": t, "problem": "refused probes state"}
                    elif repair == "host":
                        last[name] = t
                    if repair != "keep":
                        st[REFUSED_PROBES_LAST_KEY] = last
                    with contextlib.suppress(OSError):
                        _save(st)
                return Reservation(False, reason)
            prev = last.get(name)
            last[name] = t
            st[REFUSED_PROBES_LAST_KEY] = last
            _save(st)
            return Reservation(True, at=t, prev=prev, host=name)
    except LockBusy as e:
        return Reservation(False, f"skipped; {e}; refused probes not reserved")
    except (HostLockIOError, OSError, ValueError, OverflowError, TypeError) as e:
        text = str(e) if str(e).startswith("host lock state unusable") else str(_unusable(e))
        return Reservation(False, f"skipped; {text}, refused probes fail closed")


def release_refused_probes(res, wait=1.0, attempts=3):
    """Undo a reservation when NO refused-path probe was sent (quiet window or busy lock on
    every path). Restores the previous value only if the entry still holds this reservation's
    time. Tries `attempts` times, waiting up to `wait` seconds for the lock each time. If every
    try fails, the reservation is written to the release-pending file instead, so the next
    reserve undoes it under the lock (it is never reported as a send). Returns True when the
    reservation was released or recorded as pending, False when even that failed (the
    reservation then stays: fail closed)."""
    if not res or not res.host:
        return True
    err = None
    for _ in range(max(1, attempts)):
        try:
            with _locked(wait):
                st = _load()
                raw = st.get(REFUSED_PROBES_LAST_KEY)
                if not isinstance(raw, dict) or raw.get(res.host) != res.at:
                    return True
                last = dict(raw)
                if res.prev is None:
                    last.pop(res.host, None)
                else:
                    last[res.host] = res.prev
                st[REFUSED_PROBES_LAST_KEY] = last
                _save(st)
                return True
        except (LockBusy, HostLockIOError, OSError) as e:
            err = e
    try:
        _note_release_pending(res)
    except (OSError, LockBusy) as e:
        print(f"host_lock: refused-probes reservation kept ({type(e).__name__}: {e})", file=sys.stderr)
        return False
    print(f"host_lock: refused-probes reservation not released ({type(err).__name__}: {err}); "
          "recorded as pending, the next run undoes it", file=sys.stderr)
    return True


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
        raise NotRegularFile(f"{os.path.basename(path)} is a symlink")
    if not stat.S_ISREG(st.st_mode):
        raise NotRegularFile(f"{os.path.basename(path)} is not a regular file")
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
            raise NotRegularFile(f"{os.path.basename(path)} is not a regular file or not ours")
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
