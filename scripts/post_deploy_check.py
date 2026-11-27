#!/usr/bin/env python3
"""Read-only post-deploy check and hourly watch for Platform Base (platform.sourflour.org).

Owner: Skills. Skill: platform-post-deploy-check. Plan brief S6 (PLAN_V1_TO_DEEP.md section 7).

Only HTTPS GETs. Never signs in, never sends a cookie, token or password, never follows a
redirect, never touches the server. Writes only under --out-dir (default hello-db-status/health).

  post_deploy_check.py --pin <full sha>                 one check, writes <time>-<sha12>.md
  post_deploy_check.py --pin <full sha> --watch         hourly mode: quiet unless status changes
  post_deploy_check.py --pin-file health/pin.txt ...    pin from the last non-comment line of a box file
  options: --origin-sha SHA --origin-tree TREE          Origin main to compare with box main
           --max-ingest-age-hours N                     turn on the last_ingest freshness check
           --base URL                                   default https://platform.sourflour.org
           --refused-probes=deploy                      after a deploy, probe /.env, /platform.db, /.git/ and /.git/HEAD
                                                        (at most once per host per 60 minutes; one-shot runs only,
                                                        rejected with --watch, exit 2)
           --no-refused-probes                          skip those probes (default; kept so existing callers still work)

Results per check: PASS, FAIL, UNVERIFIED (cannot be checked yet, never a failure),
THROTTLED (HTTP 429 after at most one retry, never a failure on a single run),
QUIET (no probe sent: the box-wide host quiet window from scripts/host_lock.py is open; counted
like THROTTLED, so a stuck window still becomes BLIND), BLIND (watch only: QUIET or THROTTLED on 4
runs in a row, reason "not checked for N runs (host quiet window)"; it alerts and exits 1, but it is
not FAIL: nothing says the site is down), SKIPPED (refused-path probes not sent because they were not requested, because
--no-refused-probes was set, or because they already ran for that host within 60 minutes;
never counted as PASS or as UNVERIFIED) or INFO. The 60 minute cap is checked and the send is
recorded in one host-lock hold BEFORE the first refused-path probe (host_lock.reserve_refused_probes),
so a crash mid-send still counts. It fails closed: a corrupt or unreadable host-lock state, a bad
or far-future time, or a busy lock skips the probes and the SKIPPED row says why. Only a truly
absent state (first run) or a send 60 minutes old or more lets them go out. If no refused-path
probe was actually sent (quiet window or busy lock on every path), the reservation is undone.
Overall is FAIL if any check is FAIL, else BLIND if any check is BLIND, else PENDING if any check is
PENDING, else QUIET if any check is QUIET or THROTTLED, else "PASS with UNVERIFIED" if any check is UNVERIFIED, else PASS.
If any check is SKIPPED, that line names it: "PASS with SKIPPED", "PASS with UNVERIFIED and SKIPPED",
or FAIL/BLIND/PENDING/QUIET with ", refused probes skipped" appended. A quiet or throttled run is never
rolled up as "PASS with UNVERIFIED". A watch run whose head line is printed also adds
"refused probes skipped, not checked" when any row is SKIPPED and the overall string does not already
say it. FAIL or BLIND then SKIPPED is CHANGED, not RECOVERED, and exits 1: the check was not re-run,
so it is not a clean recovery.
Every probe goes through scripts/host_lock.py: one flock, one min gap and one quiet window shared
with every other caller on the box (bakery and staging curls use scripts/host_curl.sh). The
checker passes a caller tag to the lock and log calls and does not set HOST_LOCK_CALLER in the
process environment. If HOST_LOCK_CALLER is unset, empty, or only whitespace, the logged tag is
post-deploy-check so the checker shows up by name; a non-empty explicit value always wins
(Prime's hourly watch sets platform-watch). A 429
with Retry-After over RETRY_AFTER_CAP is THROTTLED at once, with no retry inside the block.
Only the first DEFAULT_RETRY_BUDGET (2) throttled probes in a run get that retry; later 429s are
THROTTLED at once, with no wait. In watch mode a QUIET or THROTTLED check turns BLIND after 4 runs in
a row (RATE_LIMIT_ESCALATE_RUNS; deployed_sha keeps its own UNVERIFIED_BEST_ESCALATE_RUNS, also 4).
It never turns FAIL for that: a quiet window or a 429 is our host problem, not proof the site is
down. Only a real answer from the host resets the streak: a 2xx, 3xx, or a 4xx other than 429. A timeout
(no response), a 429 or a 5xx never counts as answered, so those leave the streak alone: this
includes deployed_sha when every version path times out or returns 5xx (that used to be UNVERIFIED
with answered True and cleared a BLIND), a status_page 503 (INFO, not a verdict), and login_hsts
PASS on a 429 that still carries an HSTS header. The streak is kept in watch-state.json under
rate_limit_streak. SKIPPED rows, transient failures (timeout, 5xx, host lock busy), rows with no
verdict and other QUIET runs leave it as it is. If the streak was already BLIND, a timeout or 5xx
keeps the row BLIND (UNCHANGED, exit 1) rather than dropping the alert. A real content failure
(/health/live without status ok, or /.env answering 200 on a post-deploy run) is FAIL on the
first run, BLIND streak or not.
The deployed SHA is UNVERIFIED until the site exposes a version endpoint (none on e7d283b), or
while that endpoint answers "sha": null with no other sha-like field (update.sh has not written
VERSION_FILE yet). A 429 on a version path is THROTTLED, not UNVERIFIED. The
first of VERSION_PATHS that answers 200 with a JSON field sha, git_sha, release_sha or version
holding a 40 character hex SHA is compared with the pin; a mismatch is FAIL.

Exit codes: 0 no FAIL or BLIND, 1 at least one FAIL (watch: or BLIND), 2 usage error.
Watch mode prints nothing and writes nothing while the status signature is unchanged and the
run is clean (exit 0). A standing FAIL or BLIND (same signature, exit 1) prints one UNCHANGED
line and writes no report, so empty output plus a nonzero exit is reserved for real errors.
An unanswered row whose last known state is FAIL or BLIND (for example a version-path 5xx
after a SHA mismatch) counts as a standing FAIL or BLIND too: one UNCHANGED line, exit 1.
On a change it writes a report and prints one ALERT, CHANGED or RECOVERED block for the routine
to relay.
Transient failures (timeout, connection error, 5xx) must repeat on two runs in a row before
they alert; content failures (wrong env, jobs failed, a secret path served, SHA mismatch)
alert on the first run.
"""
import argparse
import fcntl
import math
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import host_lock  # noqa: E402  box-wide lock, gap and quiet window (scripts/host_lock.py)

DEFAULT_BASE = "https://platform.sourflour.org"
STATUS_DIR = os.environ.get("STATUS_DIR", "/workspace/hello-db-status")
VERSION_PATHS = ("/health/version", "/version", "/api/v1/version")
REFUSED_PATHS = ("/.env", "/platform.db", "/.git/", "/.git/HEAD")
REFUSED_PROBES_OPT_IN = "deploy"
REFUSED_SKIP_NOT_REQUESTED = "not requested; run with --refused-probes=deploy after a deploy"
REFUSED_SKIP_NO_FLAG = "skipped by --no-refused-probes, runs after deploy"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
UA = "platform-post-deploy-check/1 (read only)"
DEFAULT_LOCK_CALLER = "post-deploy-check"  # used when HOST_LOCK_CALLER is unset, empty, or only whitespace
RETRY_AFTER_CAP = 30.0  # seconds; a 429 waits at most this long, once; a longer host block is not retried
QUIET = "QUIET"  # status from get() when the host quiet window is open and no probe was sent
CHECKER_LOCK_WAIT = 30.0  # seconds one probe waits for the box-wide host lock (outside callers: 120)
RETRY_DEFAULT_WAIT = 5.0  # seconds when Retry-After is missing or not a number
DEFAULT_PROBE_DELAY = 2.0  # seconds between probes; 0.5 s bursts tripped the host rate limit (Nov 14 to 17)
DEFAULT_RETRY_BUDGET = 2  # 429 retries per run; a throttled host gets at most this many extra waits and GETs
# Checks whose best result today is UNVERIFIED (no version endpoint on the site). They keep their own
# threshold, so a change to RATE_LIMIT_ESCALATE_RUNS never moves deployed_sha.
UNVERIFIED_BEST = frozenset({"deployed_sha"})
BLIND = "BLIND"  # row state: QUIET or THROTTLED on this many watch runs in a row, so the check has gone dark
RATE_LIMIT_ESCALATE_RUNS = 4  # watch runs in a row of QUIET or THROTTLED before BLIND (never FAIL)
UNVERIFIED_BEST_ESCALATE_RUNS = 4  # same, for checks in UNVERIFIED_BEST

sleep = time.sleep  # injectable: tests replace it so nothing really waits
CHECKER_PATH = os.path.abspath(__file__)  # injectable: tests point it into a scratch repo
CHECKER_REL = "scripts/post_deploy_check.py"
PROBE_DELAY = DEFAULT_PROBE_DELAY
DEFAULT_MIN_WATCH_GAP = 1200.0  # seconds; hourly runs with +/-15 min flex can land ~30 min apart, so 20 min keeps those and still stops a quick rerun
_probes = 0
_retries_left = DEFAULT_RETRY_BUDGET  # reset by main() at the start of every run
_lock_busy = ""  # set on the first LockBusy in a run; later probes fail fast. Reset by main()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # never follow: a redirect is reported as is
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def lock_caller_tag():
    """Caller tag to pass to the lock and log calls. Does not change os.environ.

    Unset, empty, or only whitespace falls back to post-deploy-check. A non-empty explicit
    value always wins, including Prime's hourly watch tag platform-watch.
    """
    raw = os.environ.get("HOST_LOCK_CALLER", "")
    return DEFAULT_LOCK_CALLER if not raw.strip() else raw


def get(base, path, timeout):
    """One GET. Returns (status or None or QUIET, headers dict, body text, error text).

    Waits PROBE_DELAY seconds before every probe except the first, to space requests out.
    Runs under the box-wide host lock; while its quiet window is open nothing is sent and the
    status is QUIET with the "QUIET: host quiet window until ..." text as the error.
    """
    global _probes, _lock_busy
    tag = lock_caller_tag()
    host = urlparse(base).hostname or ""
    if _lock_busy:  # one stuck holder must not cost CHECKER_LOCK_WAIT per probe
        host_lock.log_event(host, path, "skipped", "busy", tag=tag)
        return None, {}, "", _lock_busy + "; later probes in this run not sent"
    try:
        msg = host_lock.quiet_message()
    except (host_lock.HostLockIOError, OSError) as e:
        return None, {}, "", str(e) if "host lock state unusable" in str(e) else f"host lock state unusable ({type(e).__name__}: {e})"
    if msg:  # cheap pre-check, so a quiet run does not sleep PROBE_DELAY per probe
        host_lock.log_event(host, path, "skipped", "quiet", tag=tag)
        return QUIET, {}, "", msg
    if _probes and PROBE_DELAY > 0:
        sleep(PROBE_DELAY)
    _probes += 1
    try:
        return host_lock.run_probe(host, lambda: _raw_get(base, path, timeout),
                                   wait=CHECKER_LOCK_WAIT, path=path, tag=tag)
    except host_lock.QuietWindow as q:
        return QUIET, {}, "", str(q)
    except host_lock.LockBusy as e:
        _lock_busy = str(e)
        return None, {}, "", _lock_busy
    except (host_lock.HostLockIOError, OSError) as e:
        return None, {}, "", str(e) if str(e).startswith("host lock state unusable") else f"host lock state unusable ({type(e).__name__}: {e})"


def _raw_get(base, path, timeout):
    req = urllib.request.Request(base + path, headers={"User-Agent": UA, "Accept": "*/*"})
    try:
        with OPENER.open(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(65536).decode("utf-8", "replace"), ""
    except urllib.error.HTTPError as e:
        body = e.read(65536).decode("utf-8", "replace") if e.fp else ""
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, body, ""
    except Exception as e:  # noqa: BLE001  timeout, DNS, TLS, refused
        return None, {}, "", f"{type(e).__name__}: {str(e)[:120]}"


def retry_wait(headers):
    """Seconds to wait after a 429: Retry-After capped at RETRY_AFTER_CAP, else the default."""
    raw = (headers or {}).get("retry-after", "")
    try:
        v = float(str(raw).strip())
    except ValueError:
        return RETRY_DEFAULT_WAIT
    if v != v or v < 0:  # nan or negative
        return RETRY_DEFAULT_WAIT
    return min(v, RETRY_AFTER_CAP)


def get_health(base, path, timeout):
    """GET: on 429 retry at most once after a capped wait, while the run's retry budget lasts.

    Never loops. Once DEFAULT_RETRY_BUDGET retries are spent, a 429 is returned at once.
    """
    global _retries_left
    s, h, body, err = get(base, path, timeout)
    if s != 429:
        return s, h, body, err
    if host_lock.classify(s, h) == host_lock.HOST_BLOCK:
        block = host_lock.host_block_seconds(h)
        if block > RETRY_AFTER_CAP:  # a retry would land inside the block and extend it
            return s, h, body, (f"Retry-After {block:.0f} s is over the {RETRY_AFTER_CAP:.0f} s cap, "
                                "retry skipped")
    if _retries_left > 0:
        _retries_left -= 1
        wait = retry_wait(h)
        date_wait = host_lock.retry_after_seconds(h)  # an HTTP date Retry-After, in seconds
        sleep(max(wait, date_wait) if date_wait is not None and date_wait <= RETRY_AFTER_CAP else wait)
        s, h, body, err = get(base, path, timeout)
    return s, h, body, err


def as_json(body):
    try:
        return json.loads(body)
    except ValueError:
        return None


def host_answered(status):
    """True only when the host really answered: 2xx, 3xx, or a 4xx other than 429.

    A redirect (3xx) is a real host answer. A timeout (status None), a 429, a 5xx and QUIET are
    not answers and must not reset a watch streak.
    """
    return isinstance(status, int) and 200 <= status < 500 and status != 429


def result(name, state, detail, transient=False, rate_limited=False, answered=True):
    """answered=False marks a row that carries no verdict from the host (nothing was really checked)."""
    return {"name": name, "state": state, "detail": detail, "transient": transient,
            "rate_limited": rate_limited, "answered": answered}


def http_fail(name, status, err):
    if status is None:
        return result(name, "FAIL", f"no answer ({err})", transient=True, answered=False)
    if status == QUIET:
        return result(name, "QUIET", err, rate_limited=True, answered=False)
    if status == 429:
        return result(name, "THROTTLED", f"HTTP {status} rate limited" + (f"; {err}" if err else ""),
                      rate_limited=True, answered=False)
    return result(name, "FAIL", f"HTTP {status}", transient=status >= 500,
                  answered=host_answered(status))


def check_live(base, t):
    s, _, body, err = get_health(base, "/health/live", t)
    if s != 200:
        return http_fail("health_live", s, err)
    j = as_json(body)
    if isinstance(j, dict) and j.get("status") == "ok":
        return result("health_live", "PASS", '200 {"status":"ok"}')
    return result("health_live", "FAIL", f"200 but body is not status ok: {body[:80]!r}")


def health_children(status, err):
    """jobs_failed, data and scheduler when /health did not return 200, so they stay in the table."""
    names = ("jobs_failed", "data", "scheduler")
    if status == QUIET:
        return [result(n, "QUIET", err, rate_limited=True, answered=False) for n in names]
    if status == 429:
        detail = "HTTP 429 rate limited; not checked" + (f"; {err}" if err else "")
        return [result(n, "THROTTLED", detail, rate_limited=True, answered=False) for n in names]
    if status is None:
        detail = "not checked; /health did not return 200" + (f" ({err})" if err else "")
    elif status != 200:
        detail = f"not checked; /health did not return 200 (HTTP {status})"
    else:
        detail = "not checked; /health returned 200 but not JSON"
    return [result(n, "UNVERIFIED", detail, answered=False) for n in names]


def check_health(base, t, max_ingest_hours, now):
    out = []
    s, _, body, err = get_health(base, "/health", t)
    if s != 200:
        return [http_fail("health", s, err)] + health_children(s, err)
    j = as_json(body)
    if not isinstance(j, dict):
        return [result("health", "FAIL", "200 but not JSON")] + health_children(200, "200 but not JSON")
    checks = j.get("checks") or {}
    db = checks.get("database") or {}
    jobs = checks.get("jobs") or {}
    data = checks.get("data") or {}
    problems = []
    if j.get("status") != "ok":
        problems.append(f"status {j.get('status')!r}")
    if j.get("env") != "production":
        problems.append(f"env {j.get('env')!r}, expected production")
    if db.get("status") != "ok":
        problems.append(f"database {db.get('status')!r}")
    out.append(result("health", "FAIL" if problems else "PASS",
                      "; ".join(problems) or f"status ok, env production, database ok ({db.get('dialect')})"))
    failed = jobs.get("failed")
    if not isinstance(failed, int):
        out.append(result("jobs_failed", "FAIL", "jobs.failed missing from /health"))
    else:
        out.append(result("jobs_failed", "PASS" if failed == 0 else "FAIL",
                          f"failed {failed}, queued {jobs.get('queued')}"))
    last = data.get("last_ingest")
    info = f"series {data.get('series')}, errors_24h {data.get('errors_24h')}, last_ingest {last and last.get('finished_at')}"
    if max_ingest_hours is None:
        out.append(result("data", "INFO", info + " (freshness check off until Phase 1 data is on)"))
    elif not last or not last.get("finished_at"):
        out.append(result("data", "FAIL", info + f"; no ingest yet, limit {max_ingest_hours} h"))
    else:
        try:
            ts = datetime.fromisoformat(last["finished_at"].replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            age = (now - ts).total_seconds() / 3600
            out.append(result("data", "PASS" if age <= max_ingest_hours else "FAIL",
                              info + f"; age {age:.1f} h, limit {max_ingest_hours} h"))
        except ValueError:
            out.append(result("data", "FAIL", info + "; finished_at unreadable"))
    out.append(result("scheduler", "INFO", f"in_process {(checks.get('scheduler') or {}).get('in_process')}"))
    return out


def check_login(base, t):
    s, h, _, err = get_health(base, "/login", t)
    hsts = (h or {}).get("strict-transport-security", "")
    if "max-age=" in hsts and s in (200, 429):
        # A 429 can still carry HSTS, but it is not a real answer and must not reset a streak.
        return result("login_hsts", "PASS", f"{s}, HSTS {hsts}", answered=host_answered(s))
    if s != 200:
        return http_fail("login_hsts", s, err)
    return result("login_hsts", "FAIL", "200 but no Strict-Transport-Security header")


def check_status_page(base, t):
    s, _, _, err = get_health(base, "/status", t)
    if s in (429, QUIET):
        return http_fail("status_page", s, err)
    return result("status_page", "INFO", f"HTTP {s}" if s else f"no answer ({err})",
                  answered=host_answered(s))


def refused_cap_reason(last):
    return host_lock.refused_cap_text(last)


def check_refused(base, t, skip=False, requested=False):
    if skip:
        reason = REFUSED_SKIP_NO_FLAG
        return [result("refused " + p, "SKIPPED", reason, answered=False) for p in REFUSED_PATHS]
    if not requested:
        reason = REFUSED_SKIP_NOT_REQUESTED
        return [result("refused " + p, "SKIPPED", reason, answered=False) for p in REFUSED_PATHS]
    host = urlparse(base).hostname or ""
    if _lock_busy:  # one stuck holder already cost this run its wait; do not wait again
        reason = f"skipped; {_lock_busy}; refused probes not reserved"
        return [result("refused " + p, "SKIPPED", reason, answered=False) for p in REFUSED_PATHS]
    # Check the cap and record the send in one host-lock hold, before anything goes out.
    res = host_lock.reserve_refused_probes(host, wait=CHECKER_LOCK_WAIT)
    if not res:
        print(f"refused probes {res.reason}", file=sys.stderr)
        return [result("refused " + p, "SKIPPED", res.reason, answered=False) for p in REFUSED_PATHS]
    out = []
    sent = False
    for p in REFUSED_PATHS:
        s, _, _, err = get_health(base, p, t)
        name = "refused " + p
        if s != QUIET and not _no_probe(err):
            sent = True
        if s is None:
            out.append(result(name, "FAIL", f"no answer ({err})", transient=True, answered=False))
        elif s == QUIET:
            out.append(http_fail(name, s, err))
        elif s in (403, 404):
            out.append(result(name, "PASS", f"HTTP {s}"))
        elif s == 429:  # rate limited: the path was never really answered, so it is not proven refused
            out.append(result(name, "THROTTLED", "HTTP 429 rate limited, refusal not proven",
                              rate_limited=True, answered=False))
        else:
            out.append(result(name, "FAIL", f"HTTP {s}, expected 403 or 404",
                              transient=s >= 500, answered=host_answered(s)))
    if not sent:  # nothing went out (quiet window or busy lock on every path): undo the reservation
        host_lock.release_refused_probes(res)
    return out


def _no_probe(err):
    """True when get() sent nothing because the host lock was busy or its state dir was unusable."""
    e = err or ""
    return e.startswith("host lock busy") or "host lock state unusable" in e


def find_version(base, t):
    """Returns (sha or None, path or None, note, answered).

    answered is True when at least one version path really answered (2xx, 3xx, or a 4xx other than 429).
    Timeouts, 5xx, 429, QUIET and a busy lock are not answers.
    """
    saw_429 = False
    quiet = ""
    no_probe = ""
    answered = False
    for p in VERSION_PATHS:
        s, _, body, err = get_health(base, p, t)
        if s == QUIET:
            quiet = quiet or err
            continue
        if _no_probe(err):
            no_probe = no_probe or err
            continue
        if s == 429:
            saw_429 = True
            continue
        if not host_answered(s):
            continue  # timeout or 5xx: the path was never really reached
        answered = True
        if s != 200:
            continue
        j = as_json(body)
        if isinstance(j, dict):
            for k in ("sha", "git_sha", "release_sha", "version"):
                v = str(j.get(k, "")).strip().lower()
                if SHA_RE.match(v):
                    return v, p, "", True
            # The endpoint exists but the server has not written its SHA yet (update.sh before
            # VERSION_FILE): "sha": null with no other sha-like value is unknown, not wrong.
            others = [j[k] for k in ("git_sha", "release_sha", "version") if k in j and j[k] is not None]
            if "sha" in j and j["sha"] is None and not others:
                return None, None, f"{p} answered 200 with sha null (server has not recorded its SHA)", True
        return None, p, f"{p} answered 200 without a 40 character sha field", True
    if saw_429:
        return None, None, "HTTP 429 rate limited", False
    if quiet:
        return None, None, quiet, False
    if no_probe:
        return None, None, no_probe, False
    return None, None, "no version endpoint (" + ", ".join(VERSION_PATHS) + " not 200)", answered


def check_sha(base, t, pin):
    sha, path, note, answered = find_version(base, t)
    if sha is None and path is None:
        if note.startswith("HTTP 429"):
            return result("deployed_sha", "THROTTLED",
                          note + "; deployed SHA cannot be seen from outside yet",
                          rate_limited=True, answered=False)
        if note.startswith("QUIET"):
            return result("deployed_sha", "QUIET", note + "; deployed SHA not checked",
                          rate_limited=True, answered=False)
        if _no_probe(note):
            return result("deployed_sha", "FAIL", note + "; deployed SHA not checked",
                          transient=True, answered=False)
        return result("deployed_sha", "UNVERIFIED",
                      note + "; deployed SHA cannot be seen from outside yet", answered=answered)
    if sha is None:
        return result("deployed_sha", "FAIL", note)
    if sha == pin:
        return result("deployed_sha", "PASS", f"{path} says {sha[:12]}, matches pin")
    return result("deployed_sha", "FAIL", f"{path} says {sha[:12]}, pin is {pin[:12]} (cron deploys within 15 min of a pin move)")


GIT_UNAVAILABLE = {124, 127}  # git() codes for hung or missing git: never a content FAIL


def git(repo, *args):
    """(returncode, stdout). Missing git is 127 and a hung git is 124, never a crash."""
    try:
        p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        return 127, ""
    except subprocess.TimeoutExpired:
        return 124, ""
    return p.returncode, p.stdout.strip()


def check_checker_source(path=None):
    """INFO row saying what code ran: a clean main checkout, a changed one, or a non-git export.

    INFO never enters the watch signature, so this row cannot alert; it makes drift visible in the report.
    """
    path = path or CHECKER_PATH
    d = os.path.dirname(os.path.dirname(path))
    rc, top = git(d, "rev-parse", "--show-toplevel")
    if rc:
        arch = os.environ.get("CHECKER_ARCHIVE_SHA", "").strip().lower()
        if SHA_RE.match(arch):  # set by scripts/run_checker_from_main.sh
            return result("checker_source", "INFO", f"clean archive of main {arch} ({path})")
        return result("checker_source", "INFO", f"not a git checkout ({path}); run from an export")
    _, head = git(top, "rev-parse", "HEAD")
    _, branch = git(top, "rev-parse", "--abbrev-ref", "HEAD")
    notes = []
    if branch != "main":
        notes.append(f"NOT ON MAIN (on {branch})")
    _, dirty = git(top, "status", "--porcelain", "--untracked-files=no")
    if dirty:
        notes.append(f"UNCOMMITTED CHANGES in {len(dirty.splitlines())} tracked file(s)")
    rc, _ = git(top, "diff", "--quiet", "main", "--", CHECKER_REL)
    if rc:
        notes.append("CHECKER DIFFERS FROM MAIN")
    detail = f"{top} {branch} {head[:12]}"
    return result("checker_source", "INFO", detail + ("; " + "; ".join(notes) if notes else "; clean main"))


def check_pin(repo, pin, origin_sha, origin_tree):
    out = []
    if not os.path.isdir(repo):
        return [result("pin_on_main", "UNVERIFIED", f"{repo} not found")]
    rc, main = git(repo, "rev-parse", "main")
    rc2, _ = git(repo, "cat-file", "-e", pin + "^{commit}")
    if {rc, rc2} & GIT_UNAVAILABLE:
        return [result("pin_on_main", "UNVERIFIED", f"git unavailable (rc {max(rc, rc2)}); pin not checked")]
    if rc or rc2:
        return [result("pin_on_main", "FAIL", f"pin {pin[:12]} is not a commit in {repo}")]
    rc, _ = git(repo, "merge-base", "--is-ancestor", pin, "main")
    if rc in GIT_UNAVAILABLE:
        return [result("pin_on_main", "UNVERIFIED", f"git unavailable (rc {rc}); pin not checked")]
    if rc:
        out.append(result("pin_on_main", "FAIL", f"pin {pin[:12]} is not on box main {main[:12]}"))
    else:
        _, ahead = git(repo, "rev-list", "--count", f"{pin}..main")
        out.append(result("pin_on_main", "PASS", f"pin {pin[:12]} is on box main {main[:12]} (main is {ahead} commits ahead of the pin)"))
    if origin_tree:
        rc, tree = git(repo, "rev-parse", "main^{tree}")
        if rc in GIT_UNAVAILABLE:
            out.append(result("origin_main", "UNVERIFIED", f"git unavailable (rc {rc}); Origin tree not compared"))
            return out
        ot = origin_tree.strip().lower()
        ok = len(ot) >= 7 and tree.startswith(ot)
        out.append(result("origin_main", "PASS" if ok else "FAIL",
                          f"Origin main {(origin_sha or '?')[:12]} tree {origin_tree[:8]} vs box main {main[:12]} tree {tree[:8]}"
                          + ("" if ok else "; Origin sync needed before the next release")))
    else:
        out.append(result("origin_main", "UNVERIFIED", "no --origin-tree given (read it with the Origin list_commits tool)"))
    return out


def run_checks(a, now):
    t = a.timeout
    res = [check_live(a.base, t)]
    res += check_health(a.base, t, a.max_ingest_age_hours, now)
    res.append(check_login(a.base, t))
    res.append(check_status_page(a.base, t))
    res += check_refused(a.base, t, skip=a.no_refused_probes,
                          requested=a.refused_probes == REFUSED_PROBES_OPT_IN)
    res.append(check_sha(a.base, t, a.pin))
    res += check_pin(a.repo, a.pin, a.origin_sha, a.origin_tree)
    res.append(check_checker_source())
    return res


def overall(res):
    skipped = any(r["state"] == "SKIPPED" for r in res)
    suffix = ", refused probes skipped" if skipped else ""
    if any(r["state"] == "FAIL" for r in res):
        return "FAIL" + suffix
    if any(r["state"] == BLIND for r in res):
        return "BLIND" + suffix
    if any(r["state"] == "PENDING" for r in res):
        return "PENDING" + suffix
    if any(r["state"] in ("QUIET", "THROTTLED") for r in res):
        return "QUIET" + suffix
    if any(r["state"] == "UNVERIFIED" for r in res):
        return "PASS with UNVERIFIED and SKIPPED" if skipped else "PASS with UNVERIFIED"
    if skipped:
        return "PASS with SKIPPED"
    return "PASS"


def watch_headline(kind, now_local, res, pin):
    """One watch head line: ALERT, CHANGED, RECOVERED, BASELINE or UNCHANGED.

    Uses overall() and adds the skip tail only when the overall string does not already say
    "refused probes skipped", so FAIL, BLIND, PENDING and QUIET heads never say it twice.
    """
    ov = overall(res)
    line = f"{kind} platform.sourflour.org {now_local:%Y-%m-%d %I:%M %p} PT, overall {ov}, pin {pin[:12]}"
    if any(r["state"] == "SKIPPED" for r in res) and ", refused probes skipped" not in ov:
        line += ", refused probes skipped, not checked"
    return line


def report(a, res, now_local):
    lines = [f"# Post-deploy check {now_local:%Y-%m-%d %I:%M %p} PT",
             "", f"- Site: {a.base}", f"- Pin (Danny's deploy-sha): {a.pin}",
             f"- Overall: **{overall(res)}**", "", "| Check | Result | Detail |", "|---|---|---|"]
    lines += [f"| {r['name']} | {r['state']} | {r['detail'].replace('|', '/')} |" for r in res]
    lines += ["", "Read only: HTTPS GETs, no sign-in, no cookies, no redirects followed.", ""]
    return "\n".join(lines)


def signature(res):
    return {r["name"]: r["state"] for r in res if r["state"] in ("PASS", "FAIL", "UNVERIFIED", "THROTTLED", "QUIET", "BLIND", "SKIPPED")}


def _count(v):
    """A saved streak count, or 0 when the state file holds anything but a non-negative int."""
    return v if type(v) is int and v >= 0 else 0


def escalate_after(name):
    """Watch runs in a row a check must be QUIET or THROTTLED before its row turns BLIND."""
    return UNVERIFIED_BEST_ESCALATE_RUNS if name in UNVERIFIED_BEST else RATE_LIMIT_ESCALATE_RUNS


def watch(a, res, now_local, text):
    state_file = os.path.join(a.out_dir, "watch-state.json")
    try:
        with open(state_file) as f:
            prev = json.load(f)
    except (OSError, ValueError):
        prev = {}
    if not isinstance(prev, dict):  # parsed but wrong shape: start fresh instead of crashing
        prev = {}
    streak = prev.get("transient_streak")
    streak = dict(streak) if isinstance(streak, dict) else {}
    rl_streak = prev.get("rate_limit_streak")
    rl_streak = dict(rl_streak) if isinstance(rl_streak, dict) else {}
    old = prev.get("signature")
    if old is not None and not isinstance(old, dict):  # wrong shape: treat as a first run
        old = None
    eff = []
    # QUIET or THROTTLED on 4 runs in a row turns the row BLIND (alerts, never FAIL: the site is not known
    # to be down). Only a real answer from the host resets the streak. A SKIPPED row, a transient
    # failure, a row with no verdict (answered False) or another QUIET run leaves it as it is.
    # If the streak was already BLIND, a timeout or 5xx keeps the row BLIND so the watch still alerts.
    for r in res:
        if r.get("rate_limited"):
            n = rl_streak[r["name"]] = _count(rl_streak.get(r["name"])) + 1
            if n >= escalate_after(r["name"]):
                r = dict(r, state=BLIND, detail=f"not checked for {n} runs (host quiet window)")
        elif r["state"] in ("PASS", "FAIL", "UNVERIFIED", "INFO") and not r["transient"] and r.get("answered", True):
            rl_streak.pop(r["name"], None)
        elif r["state"] != "SKIPPED":
            n = _count(rl_streak.get(r["name"]))
            if n >= escalate_after(r["name"]):
                r = dict(r, state=BLIND, detail=f"not checked for {n} runs (host quiet window)")
        eff.append(r)
    res, eff = eff, []
    for r in res:  # a transient FAIL counts only on the second run in a row
        if r["state"] == "FAIL" and r["transient"]:
            streak[r["name"]] = _count(streak.get(r["name"])) + 1
            if streak[r["name"]] < 2:
                r = dict(r, state="PENDING")
        else:
            streak.pop(r["name"], None)
        eff.append(r)
    sig = signature(eff)
    for r in eff:  # a pending transient keeps its last known state, so it is not a change yet
        if r["state"] == "PENDING":
            sig[r["name"]] = (old or {}).get(r["name"], "PASS")
        elif (not r.get("answered", True) and not r.get("rate_limited")
              and r["state"] not in ("SKIPPED", BLIND, "FAIL") and old and r["name"] in old):
            # UNVERIFIED or a 429-with-HSTS PASS is not a new verdict; keep the last known state
            # so a full-site timeout after QUIET does not post "deployed_sha: QUIET -> UNVERIFIED".
            # A confirmed transient FAIL (second timeout or 5xx) must still enter the signature
            # and alert; PENDING already covers the first of those.
            sig[r["name"]] = old[r["name"]]
    # An unanswered row whose last known state is FAIL or BLIND is still a standing alert.
    # Carry that state on the effective row so has_fail, overall() and the UNCHANGED line
    # stay FAIL or BLIND (exit 1). A 5xx on every version path used to leave deployed_sha as
    # UNVERIFIED in eff, so a standing SHA-mismatch FAIL printed nothing and exited 0.
    carried = []
    for r in eff:
        old_state = (old or {}).get(r["name"])
        if (not r.get("answered", True) and not r.get("rate_limited")
                and r["state"] not in ("SKIPPED", BLIND, "FAIL")
                and old_state in ("FAIL", BLIND)):
            r = dict(r, state=old_state)
        carried.append(r)
    eff = carried
    changed = old is not None and sig != old
    first = old is None
    new_state = {"signature": sig, "transient_streak": streak,
                 "rate_limit_streak": rl_streak, "pin": a.pin,
                 "last_change": prev.get("last_change"), "last_run": now_local.isoformat()}
    msg = ""
    if changed or first:
        fails = [r for r in eff if r["state"] in ("FAIL", BLIND)]
        old_fails = [k for k, v in (old or {}).items() if v in ("FAIL", BLIND)]
        if fails:
            head = "ALERT"
        elif old_fails and all(sig.get(k) == "PASS" for k in old_fails):
            # Fail closed (87d1624): only a real PASS clears a FAIL or a BLIND.
            # FAIL then THROTTLED is CHANGED, not RECOVERED.
            head = "RECOVERED"
        else:
            head = "BASELINE" if first else "CHANGED"
        path = write_report(a, now_local, text)
        present = {r["name"]: r["state"] for r in eff}
        diff = [f"{k}: {(old or {}).get(k, 'new')} -> {v}" for k, v in sig.items() if (old or {}).get(k) != v]
        for k, v in (old or {}).items():
            if k in sig:
                continue
            if k in present:
                diff.append(f"{k}: {v} -> {present[k]}")
            else:
                diff.append(f"{k}: {v} -> gone")
        headline = watch_headline(head, now_local, eff, a.pin)
        msg = "\n".join([headline]
                        + [f"- {r['name']}: {r['state']}: {r['detail']}" for r in fails]
                        + [f"- changed: {d}" for d in diff] + [f"- report: {path}"])
        new_state["last_change"] = now_local.isoformat()
    os.makedirs(a.out_dir, exist_ok=True)
    tmp = state_file + ".tmp"
    with open(tmp, "w") as f:
        json.dump(new_state, f, indent=1, sort_keys=True)
    os.replace(tmp, state_file)
    has_fail = any(r["state"] in ("FAIL", BLIND) for r in eff)  # BLIND exits 1 like FAIL
    # FAIL or BLIND then SKIPPED is not recovery: the check was not re-run, so exit 1 on that change.
    uncleared = any(v in ("FAIL", BLIND) and sig.get(k) == "SKIPPED" for k, v in (old or {}).items())
    if msg and not (first and a.quiet_baseline and not has_fail):  # quiet hides only a clean baseline
        print(msg)
    elif not first and not changed and has_fail:
        # Standing FAIL or BLIND: one line, no report. Empty output plus exit 1 is for real errors.
        print(watch_headline("UNCHANGED", now_local, eff, a.pin))
    return 1 if has_fail or uncleared else 0


def write_report(a, now_local, text):
    os.makedirs(a.out_dir, exist_ok=True)
    path = os.path.join(a.out_dir, f"{now_local:%Y%m%d-%H%M}-{a.pin[:12]}.md")
    with open(path, "w") as f:
        f.write(text)
    return path


def locked_watch(a):
    """One watch at a time, at most once per --min-watch-gap.

    A second watch run (overlapping, or a rerun minutes later) used to probe the host again and
    double-count the 429 streak in watch-state.json (Nov 19 7:30 PM, Nov 20 1:31 PM). A skipped run
    sends no requests and leaves watch-state.json untouched.
    """
    os.makedirs(a.out_dir, exist_ok=True)
    state_file = os.path.join(a.out_dir, "watch-state.json")
    with open(os.path.join(a.out_dir, "watch.lock"), "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("watch SKIPPED: another watch run is in progress; no probes sent")
            return 0
        try:
            age = time.time() - os.path.getmtime(state_file)
        except OSError:
            age = None
        if not a.force and age is not None and 0 <= age < a.min_watch_gap:
            print(f"watch SKIPPED: last watch run was {int(age // 60)} min ago "
                  f"(under {int(a.min_watch_gap // 60)}); no probes sent")
            return 0
        now = datetime.now(timezone.utc)
        now_local = datetime.now().astimezone()
        res = run_checks(a, now)
        text = report(a, res, now_local)
        return watch(a, res, now_local, text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    pin = ap.add_mutually_exclusive_group(required=True)
    pin.add_argument("--pin", help="full 40 character SHA Danny wrote into deploy-sha")
    pin.add_argument("--pin-file", help="box file whose last non-empty line starts with the pin SHA")
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--origin-sha")
    ap.add_argument("--origin-tree")
    ap.add_argument("--repo", default="/workspace/hello-db")
    ap.add_argument("--out-dir", default=os.path.join(STATUS_DIR, "health"))
    ap.add_argument("--timeout", type=float, default=20.0)
    ap.add_argument("--max-ingest-age-hours", type=float)
    ap.add_argument("--probe-delay", type=float, default=DEFAULT_PROBE_DELAY,
                    help="seconds between probes (default %(default)s)")
    ap.add_argument("--watch", action="store_true")
    ap.add_argument("--quiet-baseline", action="store_true", help="watch: no output on the very first run")
    ap.add_argument("--min-watch-gap", type=float, default=DEFAULT_MIN_WATCH_GAP,
                    help="watch: skip (no probes) if watch-state.json was written less than this many seconds ago")
    ap.add_argument("--force", action="store_true",
                    help="watch: run even inside --min-watch-gap (never bypasses the one-run-at-a-time lock)")
    ap.add_argument("--refused-probes", choices=(REFUSED_PROBES_OPT_IN,), metavar="deploy",
                    help="after a deploy, send /.env, /platform.db, /.git/ and /.git/HEAD "
                         "(at most once per host per 60 minutes)")
    ap.add_argument("--no-refused-probes", action="store_true",
                    help="skip /.env, /platform.db, /.git/ and /.git/HEAD "
                         "(default; kept so existing callers still work)")
    ap.add_argument("--allow-loopback-http", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.pin_file:
        try:
            with open(a.pin_file) as f:
                lines = [ln.split() for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
        except OSError as e:
            ap.error(f"cannot read --pin-file: {e}")
        a.pin = lines[-1][0] if lines else ""
    a.pin = a.pin.strip().lower()
    if not SHA_RE.match(a.pin):
        ap.error("--pin must be a full 40 character lowercase SHA")
    a.base = a.base.rstrip("/")
    if not a.base.startswith("https://"):
        if not (a.allow_loopback_http and re.match(r"^http://127\.0\.0\.1:\d+$", a.base)):
            ap.error("--base must be https:// (plain http only on 127.0.0.1 for the tests)")
    if "@" in a.base:
        ap.error("--base must not carry a user or password")
    if not math.isfinite(a.min_watch_gap) or a.min_watch_gap < 0:
        ap.error("--min-watch-gap must be 0 or more seconds")
    if not math.isfinite(a.probe_delay) or a.probe_delay < 0 or a.probe_delay > 10:
        ap.error("--probe-delay must be between 0 and 10 seconds")
    if a.watch and a.refused_probes:
        ap.error("--refused-probes=deploy cannot be combined with --watch "
                 "(refused-path probes are a one-shot after-deploy check, never hourly)")
    global PROBE_DELAY, _probes, _retries_left, _lock_busy
    PROBE_DELAY, _probes, _retries_left, _lock_busy = a.probe_delay, 0, DEFAULT_RETRY_BUDGET, ""
    if a.watch:
        return locked_watch(a)
    now = datetime.now(timezone.utc)
    now_local = datetime.now().astimezone()
    res = run_checks(a, now)
    text = report(a, res, now_local)
    path = write_report(a, now_local, text)
    print(text)
    print(f"report: {path}")
    return 1 if any(r["state"] == "FAIL" for r in res) else 0


if __name__ == "__main__":
    sys.exit(main())
