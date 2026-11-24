"""Tests for scripts/host_lock.py and scripts/host_curl.sh. Offline: fake clock, fake curl on PATH.

Run: pytest tests/test_host_lock.py. Never touches a live site; state lives under tmp_path only.
"""
import json
import os
import subprocess
import sys
import threading
import time
from email.utils import formatdate
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import host_lock as hl  # noqa: E402

T0 = 1_800_000_000.0
BLOCK = {"Retry-After": "300", "copper-block-reason": "OverClassSpam"}


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """Own state dir, no min gap, fake clock; host_lock keeps no other run-wide counters."""
    d = tmp_path / "host-lock"
    monkeypatch.setenv("HOST_LOCK_DIR", str(d))
    monkeypatch.setenv("HOST_LOCK_MIN_GAP_S", "0")
    clock = [T0]
    monkeypatch.setattr(hl, "now", lambda: clock[0])
    monkeypatch.setattr(hl, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    return clock


def answer(status, headers):
    return lambda: (status, headers, "body")


def test_constants():
    assert hl.QUIET_WINDOW_CAP_S == 900.0
    assert hl.DEFAULT_RETRY_AFTER_S == 300.0
    assert hl.DEFAULT_DIR == "/workspace/hello-db-status/host-lock"
    assert set(hl.HOSTS) == {"platform.sourflour.org", "bakery.sourflour.org", "staging.sourflour.org"}
    assert (hl.EXIT_QUIET, hl.EXIT_LOCK_BUSY) == (75, 76)


def test_classify_host_block_vs_app_only():
    assert hl.classify(429, {"Retry-After": "300"}) == hl.HOST_BLOCK
    assert hl.classify(429, {"copper-block-reason": "OverClassSpam"}) == hl.HOST_BLOCK
    assert hl.classify(429, {"Content-Type": "application/json"}) == hl.APP_ONLY
    assert hl.classify(200, BLOCK) is None


def test_quiet_window_honoured_by_second_caller(sandbox):
    hl.run_probe("bakery.sourflour.org", answer(429, BLOCK))
    sent = []
    with pytest.raises(hl.QuietWindow) as e:
        hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))
    assert sent == []
    assert str(e.value).startswith("QUIET: host quiet window until ")
    assert "429 from bakery.sourflour.org, copper-block-reason OverClassSpam" in str(e.value)
    sandbox[0] += 301
    assert hl.run_probe("staging.sourflour.org", answer(200, {}))[0] == 200


def test_app_only_429_recorded_without_window():
    hl.run_probe("bakery.sourflour.org", answer(429, {"Content-Type": "application/json"}))
    st = hl._load()
    assert st["last_app_429"]["host"] == "bakery.sourflour.org"
    assert hl.quiet_message(st) == ""
    assert hl.run_probe("bakery.sourflour.org", answer(200, {}))[0] == 200


def test_longest_retry_after_wins(sandbox):
    hl.run_probe("platform.sourflour.org", answer(429, {"Retry-After": "600"}))
    st = hl._load()  # a second, shorter block must not shorten the window
    hl.note_response(st, "bakery.sourflour.org", 429, {"Retry-After": "60"})
    assert st["quiet_until"] == T0 + 600
    assert st["longest_retry_after_s"] == 600.0
    sandbox[0] += 500  # 100 s left; a new 300 s block extends to now + 300
    hl.note_response(st, "staging.sourflour.org", 429, {"Retry-After": "300"})
    assert st["quiet_until"] == T0 + 800
    assert st["longest_retry_after_s"] == 600.0


def test_huge_retry_after_clamped_to_15_minutes(sandbox):
    hl.run_probe("platform.sourflour.org", answer(429, {"Retry-After": "86400"}))
    st = hl._load()
    assert st["quiet_until"] == T0 + 900
    assert st["longest_retry_after_s"] == 86400.0
    sandbox[0] += 899
    assert hl.quiet_message()
    sandbox[0] += 2
    assert hl.quiet_message() == ""


def test_hand_edited_window_still_capped(sandbox):
    os.makedirs(os.environ["HOST_LOCK_DIR"])
    hl._save({"quiet_until": T0 + 10 ** 9, "quiet_set_at": T0})
    sandbox[0] += 901
    assert hl.quiet_message() == ""


def test_missing_or_bad_retry_after_defaults_to_300():
    for headers in ({"copper-block-reason": "OverClassSpam"}, {"Retry-After": "soon"},
                    {"Retry-After": "-5"}, {"Retry-After": "nan"}):
        st = {}
        hl.note_response(st, "bakery.sourflour.org", 429, headers)
        assert st["quiet_until"] == T0 + 300, headers


def test_http_date_retry_after():
    when = formatdate(T0 + 120, usegmt=True)
    assert hl.retry_after_seconds({"Retry-After": when}) == pytest.approx(120.0)
    st = {}
    hl.note_response(st, "bakery.sourflour.org", 429, {"Retry-After": when})
    assert st["quiet_until"] == pytest.approx(T0 + 120)
    assert hl.retry_after_seconds({"Retry-After": formatdate(T0 - 50, usegmt=True)}) == 0.0
    assert hl.retry_after_seconds({}) is None


def test_min_gap_between_callers(sandbox, monkeypatch):
    monkeypatch.setenv("HOST_LOCK_MIN_GAP_S", "2")
    starts = []

    def probe():
        starts.append(sandbox[0])
        return 200, {}, ""
    hl.run_probe("platform.sourflour.org", probe)
    hl.run_probe("bakery.sourflour.org", probe)
    assert starts[1] - starts[0] == pytest.approx(2.0)


def test_lock_serialises_two_callers(monkeypatch):
    monkeypatch.setattr(hl, "now", time.time)
    spans = []

    def slow():
        t = time.monotonic()
        time.sleep(0.3)
        spans.append((t, time.monotonic()))
        return 200, {}, ""
    threads = [threading.Thread(target=hl.run_probe, args=(h, slow))
               for h in ("platform.sourflour.org", "bakery.sourflour.org")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert len(spans) == 2
    (a0, a1), (b0, b1) = sorted(spans)
    assert b0 >= a1  # never overlapping


def test_lock_busy_when_held(monkeypatch):
    import fcntl
    monkeypatch.setenv("HOST_LOCK_WAIT_S", "0.2")
    d = os.environ["HOST_LOCK_DIR"]
    os.makedirs(d)
    with open(os.path.join(d, "lock"), "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        with pytest.raises(hl.LockBusy):
            hl.run_probe("platform.sourflour.org", answer(200, {}))


# ---- scripts/host_curl.sh with a fake curl on PATH ----

FAKE_CURL = r"""#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_CURL_LOG"], "a") as f:
    f.write(" ".join(args) + "\n")
hdr = args[args.index("-D") + 1]
with open(hdr, "w") as f:
    f.write(os.environ["FAKE_CURL_HEADERS"].replace("|", "\r\n") + "\r\n\r\n")
"""


@pytest.fixture
def fake_curl(tmp_path):
    b = tmp_path / "bin"
    b.mkdir()
    c = b / "curl"
    c.write_text(FAKE_CURL)
    c.chmod(0o755)
    log = tmp_path / "curl.log"

    def run(headers, *args):
        env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", FAKE_CURL_LOG=str(log),
                   FAKE_CURL_HEADERS=headers, PYTHON=sys.executable)
        env.pop("HOST_CURL_BIN", None)
        p = subprocess.run(["bash", str(SCRIPTS / "host_curl.sh"), *args],
                           capture_output=True, text=True, env=env, timeout=60)
        calls = log.read_text().splitlines() if log.exists() else []
        return p, calls
    return run


def test_wrapper_records_block_then_skips_with_exit_75(fake_curl):
    url = "https://bakery.sourflour.org/"
    p, calls = fake_curl("HTTP/1.1 429 Too Many Requests|Retry-After: 300|copper-block-reason: OverClassSpam",
                         "-sS", "-o", "/dev/null", url)
    assert p.returncode == 0, p.stderr
    assert len(calls) == 1
    assert "HTTP 429 host block from bakery.sourflour.org" in p.stderr
    # the wrapper uses the real clock; the window it opened is about 300 s long
    with open(os.path.join(os.environ["HOST_LOCK_DIR"], "state.json")) as f:
        st = json.load(f)
    assert st["quiet_until"] - st["quiet_set_at"] == pytest.approx(300.0)
    assert st["last_host_block"]["host"] == "bakery.sourflour.org"
    p, calls = fake_curl("HTTP/1.1 200 OK", "-sS", "https://staging.sourflour.org/")
    assert p.returncode == hl.EXIT_QUIET == 75
    assert len(calls) == 1  # nothing sent the second time
    assert "QUIET: host quiet window until " in p.stderr
    assert "SKIPPED" not in p.stderr


def test_wrapper_app_only_429_opens_no_window(fake_curl):
    p, calls = fake_curl("HTTP/1.1 429 Too Many Requests|Content-Type: application/json",
                         "-s", "https://bakery.sourflour.org/client_error_api.php")
    assert p.returncode == 0
    assert "app-only" in p.stderr
    p, calls = fake_curl("HTTP/1.1 200 OK", "-s", "https://bakery.sourflour.org/")
    assert p.returncode == 0
    assert len(calls) == 2


def test_wrapper_usage_errors(fake_curl):
    p, calls = fake_curl("HTTP/1.1 200 OK", "-s")
    assert p.returncode == 2 and calls == []
    p, calls = fake_curl("HTTP/1.1 200 OK", "-D", "/tmp/x", "https://bakery.sourflour.org/")
    assert p.returncode == 2 and calls == []
