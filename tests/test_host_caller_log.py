"""Tests for the host-lock caller log (scripts/host_lock.py log_event) and the HOSTS group field.

Offline: fake clock, fake curl on PATH, state under tmp_path only. No test sends a request to any
real host. Test tokens are built at runtime so no secret-looking literal sits in the repo.
"""
import errno
import fcntl
import json
import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import host_lock as hl  # noqa: E402
from tests.host_lock_env import child_env  # noqa: E402

T0 = 1_800_000_000.0  # 2027-01-15 00:00:00 -08:00
BLOCK = {"Retry-After": "300", "copper-block-reason": "OverClassSpam"}
GROUP = ("platform.sourflour.org", "bakery.sourflour.org", "staging.sourflour.org", "sourflour.org",
         "www.sourflour.org", "todo.sourflour.org", "victoriasf.com", "www.victoriasf.com")
# built at runtime on purpose
TOKEN = "tk" + "-" + "q7Z" + "x" * 6 + "-" + "9f2"


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    # HOST_LOCK_DIR (under tmp_path) comes from the autouse fixture in tests/conftest.py.
    assert os.environ["HOST_LOCK_DIR"].startswith(str(tmp_path.parent) + os.sep)
    monkeypatch.setenv("HOST_LOCK_MIN_GAP_S", "0")
    monkeypatch.delenv("HOST_LOCK_CALLER", raising=False)
    clock = [T0]
    monkeypatch.setattr(hl, "now", lambda: clock[0])
    monkeypatch.setattr(hl, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(hl, "_state_unusable", False)
    monkeypatch.setattr(hl, "_log_warned", False)
    monkeypatch.setattr(hl, "_log_lock_busy", False)
    return clock


def answer(status, headers):
    return lambda: (status, headers, "body")


def log_path():
    return Path(os.environ["HOST_LOCK_DIR"]) / "callers.jsonl"


def records():
    p = log_path()
    return [json.loads(ln) for ln in p.read_text().splitlines()] if p.exists() else []


def run_quickly(fn, timeout=1.0):
    """Run fn on a thread and fail if it has not finished in timeout seconds."""
    box = []

    def run():
        try:
            box.append(("ok", fn()))
        except BaseException as e:  # noqa: BLE001  test helper must surface any hang vs error
            box.append(("err", e))

    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(timeout)
    if th.is_alive():
        pytest.fail(f"call did not finish in {timeout}s (blocked, likely a FIFO open)")
    kind, val = box[0]
    if kind == "err":
        raise val
    return val


# ---- A: one JSON line per lock event ------------------------------------------------------

def test_sent_event_has_every_field(monkeypatch):
    monkeypatch.setenv("HOST_LOCK_CALLER", "unit:test-1")
    hl.run_probe("bakery.sourflour.org", answer(429, BLOCK), path="/build_id.php")
    (r,) = records()
    assert r["ts"] == "2027-01-15T00:00:00-08:00"  # Pacific time with offset (the epoch is 2027-01-15 08:00 UTC)
    assert r["epoch"] == T0
    c = r["caller"]
    assert c["pid"] == os.getpid() and c["ppid"] == os.getppid()
    assert c["parent"] == Path(f"/proc/{os.getppid()}/comm").read_text().strip()
    assert c["script"] == os.path.realpath(sys.argv[0]) and c["tag"] == "unit:test-1"
    assert (r["host"], r["group"], r["path"]) == ("bakery.sourflour.org", True, "/build_id.php")
    assert (r["outcome"], r["reason"], r["status"]) == ("sent", "", 429)
    assert r["copper_block_reason"] == "OverClassSpam" and r["retry_after"] == "300"


def test_sent_without_block_headers_omits_them():
    hl.run_probe("www.victoriasf.com", answer(200, {"Content-Type": "text/html"}), path="/")
    (r,) = records()
    assert r["status"] == 200 and "copper_block_reason" not in r and "retry_after" not in r


def test_skipped_quiet_busy_io_exec_reasons(sandbox):
    hl.run_probe("platform.sourflour.org", answer(429, BLOCK), path="/a")
    with pytest.raises(hl.QuietWindow):
        hl.run_probe("todo.sourflour.org", answer(200, {}), path="/b")
    sandbox[0] += 400  # window over
    d = Path(os.environ["HOST_LOCK_DIR"])
    with open(d / "lock", "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        with pytest.raises(hl.LockBusy):
            hl.run_probe("sourflour.org", answer(200, {}), wait=0.1, path="/c")
    (d / "state.json.tmp").mkdir()  # the state write test fails: nothing is sent
    with pytest.raises(hl.HostLockIOError):
        hl.run_probe("www.sourflour.org", answer(200, {}), path="/d")
    (d / "state.json.tmp").rmdir()
    hl._state_unusable = False  # the failed save above latched it for this process

    def no_curl():
        raise hl.CurlExecError("no curl")
    with pytest.raises(hl.CurlExecError):
        hl.run_probe("victoriasf.com", no_curl, path="/e")
    got = [(r["host"], r["path"], r["outcome"], r["reason"], r["status"]) for r in records()]
    assert got == [("platform.sourflour.org", "/a", "sent", "", 429),
                   ("todo.sourflour.org", "/b", "skipped", "quiet", None),
                   ("sourflour.org", "/c", "skipped", "busy", None),
                   ("www.sourflour.org", "/d", "skipped", "io", None),
                   ("victoriasf.com", "/e", "skipped", "exec", None)]


def test_earlier_failed_save_is_logged_as_io():
    hl._mark_state_unusable()
    with pytest.raises(hl.HostLockIOError):
        hl.run_probe("bakery.sourflour.org", answer(200, {}), path="/x")
    assert [(r["outcome"], r["reason"]) for r in records()] == [("skipped", "io")]


def test_run_probe_quiet_and_io_skips_log_the_passed_tag(monkeypatch, sandbox):
    monkeypatch.setenv("HOST_LOCK_CALLER", "env-tag")
    hl.run_probe("platform.sourflour.org", answer(429, BLOCK), path="/a", tag="setup-tag")
    with pytest.raises(hl.QuietWindow):
        hl.run_probe("todo.sourflour.org", answer(200, {}), path="/b", tag="quiet-tag")
    sandbox[0] += 400  # window over, so the next failure is io rather than quiet
    d = Path(os.environ["HOST_LOCK_DIR"])
    (d / "state.json.tmp").mkdir()
    with pytest.raises(hl.HostLockIOError):
        hl.run_probe("www.sourflour.org", answer(200, {}), path="/d", tag="io-tag")
    skipped = {r["reason"]: r["caller"]["tag"] for r in records() if r["outcome"] == "skipped"}
    assert skipped["quiet"] == "quiet-tag"
    assert skipped["io"] == "io-tag"
    assert skipped["quiet"] != "env-tag" and skipped["io"] != "env-tag"


def test_in_group():
    for h in GROUP:
        assert hl.in_group(h) and hl.in_group(h.upper() + ".")
    for h in ("example.com", "sourflour.org.evil.example", "evilsourflour.org", "", None):
        assert not hl.in_group(h)
    hl.run_probe("example.com", answer(200, {}), path="/")
    assert records()[0]["group"] is False


def test_unknown_host_is_still_locked_not_refused():
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    sent = []
    with open(d / "lock", "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        with pytest.raises(hl.LockBusy):
            hl.run_probe("example.com", lambda: sent.append(1) or (200, {}, ""), wait=0.1, path="/")
    assert sent == []
    assert records()[0]["host"] == "example.com"
    assert records()[0]["group"] is False
    assert (records()[0]["outcome"], records()[0]["reason"]) == ("skipped", "busy")


# ---- checklist 1: never log secrets ---------------------------------------------------------

def test_query_fragment_and_response_cookies_never_logged():
    hl.run_probe("bakery.sourflour.org",
                 answer(200, {"Set-Cookie": "sid=" + TOKEN, "Authorization": "Bearer " + TOKEN}),
                 path=f"/login.php?token={TOKEN}&x=1#frag-{TOKEN}")
    text = log_path().read_text()
    assert TOKEN not in text and "frag-" not in text and "token=" not in text
    assert records()[0]["path"] == "/login.php"
    for name in ("state.json",):
        assert TOKEN not in (Path(os.environ["HOST_LOCK_DIR"]) / name).read_text()


def test_fragment_only_is_stripped_from_logged_path():
    # Query is absent, so only the # split can drop the fragment (a ?-only clean would miss this).
    hl.run_probe("bakery.sourflour.org", answer(200, {}), path=f"/login.php#frag-{TOKEN}")
    text = log_path().read_text()
    assert TOKEN not in text and "frag-" not in text and "#" not in records()[0]["path"]
    assert records()[0]["path"] == "/login.php"


def test_params_are_stripped_from_logged_path():
    hl.run_probe("bakery.sourflour.org",
                 answer(200, {}),
                 path=f"/login.php;sid={TOKEN}?next=1#frag-{TOKEN}")
    text = log_path().read_text()
    assert TOKEN not in text and "sid=" not in text and "next=" not in text
    assert ";" not in records()[0]["path"] and records()[0]["path"] == "/login.php"


def test_params_are_stripped_per_path_segment():
    # A first-semicolon cut would log /a;x=1/b/c as /a and drop later segments.
    assert hl.clean_path("/a;x=1/b/c") == "/a/b/c"
    assert hl.clean_path("/a;x=1/b;y=2/c;z=3") == "/a/b/c"
    hl.run_probe("bakery.sourflour.org",
                 answer(200, {}),
                 path=f"/a;sid={TOKEN}/b/c;x=1?next=1#frag-{TOKEN}")
    text = log_path().read_text()
    assert TOKEN not in text and "sid=" not in text and "x=1" not in text
    assert ";" not in records()[0]["path"] and records()[0]["path"] == "/a/b/c"


FAKE_CURL = """#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_CURL_LOG"], "a") as f:
    f.write(" ".join(args) + "\\n")
hdr = args[args.index("-D") + 1]
with open(hdr, "w") as f:
    f.write(os.environ.get("FAKE_CURL_HEADERS", "HTTP/1.1 200 OK").replace("|", "\\r\\n") + "\\r\\n\\r\\n")
"""


@pytest.fixture
def fake_curl(tmp_path):
    b = tmp_path / "bin"
    b.mkdir()
    (b / "curl").write_text(FAKE_CURL)
    (b / "curl").chmod(0o755)
    log = tmp_path / "curl.log"

    def run(*args, **extra_env):
        env = child_env(PATH=f"{b}:{os.environ['PATH']}", FAKE_CURL_LOG=str(log), PYTHON=sys.executable)
        env.pop("HOST_CURL_BIN", None)
        env.update(extra_env)
        t = time.monotonic()
        p = subprocess.run(["bash", str(SCRIPTS / "host_curl.sh"), *args], capture_output=True, text=True,
                           env=env, timeout=60)
        p.elapsed = time.monotonic() - t
        return p, (log.read_text().splitlines() if log.exists() else [])
    return run


def test_wrapper_logs_path_only_not_query_headers_or_cookies(fake_curl):
    p, calls = fake_curl("-sS", "-H", "Authorization: Bearer " + TOKEN, "-H", "Cookie: sid=" + TOKEN,
                         "-b", "sid=" + TOKEN, "--user", "u:" + TOKEN,
                         f"https://bakery.sourflour.org/dir/x.php?key={TOKEN}#f{TOKEN}",
                         HOST_LOCK_CALLER="probe:wrapper")
    assert p.returncode == 0, p.stderr
    assert len(calls) == 1
    text = log_path().read_text()
    assert TOKEN not in text
    (r,) = records()
    assert (r["host"], r["path"], r["outcome"], r["status"]) == ("bakery.sourflour.org", "/dir/x.php", "sent", 200)
    assert r["caller"]["tag"] == "probe:wrapper"
    assert r["caller"]["script"].endswith("host_lock.py")
    assert r["caller"]["parent"] == Path(f"/proc/{os.getpid()}/comm").read_text().strip()


def test_host_curl_passes_host_lock_caller_through_to_logged_tag(fake_curl):
    p, calls = fake_curl("-sS", "https://bakery.sourflour.org/health",
                         HOST_LOCK_CALLER="platform-watch")
    assert p.returncode == 0, p.stderr
    assert calls
    assert records()[0]["caller"]["tag"] == "platform-watch"
    assert records()[0]["path"] == "/health"


def test_host_curl_logs_empty_tag_when_host_lock_caller_is_unset(fake_curl):
    p, calls = fake_curl("-sS", "https://bakery.sourflour.org/")
    assert p.returncode == 0, p.stderr
    assert "HOST_LOCK_CALLER" not in os.environ
    assert records()[0]["caller"]["tag"] == ""


def test_host_curl_logs_empty_tag_when_host_lock_caller_is_empty(fake_curl):
    # host_curl.sh passes HOST_LOCK_CALLER through with no default of its own.
    p, calls = fake_curl("-sS", "https://bakery.sourflour.org/", HOST_LOCK_CALLER="")
    assert p.returncode == 0, p.stderr
    assert records()[0]["caller"]["tag"] == ""
    assert records()[0]["caller"]["tag"] != "post-deploy-check"


def test_host_curl_whitespace_tag_is_cleaned_not_checker_fallback(fake_curl):
    # Whitespace is not a checker fallback here: clean_tag turns each bad character into _.
    raw = " \t "
    p, calls = fake_curl("-sS", "https://bakery.sourflour.org/", HOST_LOCK_CALLER=raw)
    assert p.returncode == 0, p.stderr
    assert records()[0]["caller"]["tag"] == hl.clean_tag(raw)
    assert records()[0]["caller"]["tag"] == "___"
    assert records()[0]["caller"]["tag"] != "post-deploy-check"


def test_wrapper_strips_params_and_fragment_from_url(fake_curl):
    p, calls = fake_curl("-sS", f"https://bakery.sourflour.org/dir/x.php;sid={TOKEN}?key={TOKEN}#f{TOKEN}")
    assert p.returncode == 0, p.stderr
    assert len(calls) == 1
    text = log_path().read_text()
    assert TOKEN not in text and "sid=" not in text
    assert records()[0]["path"] == "/dir/x.php"


def test_host_curl_usage_line_names_lock_wait():
    text = (SCRIPTS / "host_curl.sh").read_text()
    usage = [ln for ln in text.splitlines() if "Usage:" in ln]
    assert usage and "--lock-wait" in usage[0]


def test_host_lock_usage_line_names_lock_wait(capsys):
    assert hl.main([]) == 2
    err = capsys.readouterr().err
    usage = [ln for ln in err.splitlines() if ln.startswith("usage:")]
    assert usage and "--lock-wait" in usage[0]


# ---- checklist 2: size cap and safe concurrent appends --------------------------------------

def test_rotates_to_one_old_file_at_the_cap(monkeypatch):
    monkeypatch.setattr(hl, "CALLER_LOG_MAX_BYTES", 3000)
    for i in range(60):
        hl.log_event("bakery.sourflour.org", f"/p{i}", "sent", status=200)
    d = Path(os.environ["HOST_LOCK_DIR"])
    assert sorted(x.name for x in d.iterdir() if x.name.startswith("callers.jsonl")) == ["callers.jsonl", "callers.jsonl.1"]
    for name in ("callers.jsonl", "callers.jsonl.1"):
        assert (d / name).stat().st_size <= 3000
        assert all(json.loads(ln) for ln in (d / name).read_text().splitlines())
    assert records()[-1]["path"] == "/p59"  # the newest line is in the live file
    old = [json.loads(ln) for ln in (d / "callers.jsonl.1").read_text().splitlines()]
    assert old and int(old[-1]["path"][2:]) < int(records()[0]["path"][2:])
    assert oct((d / "callers.jsonl").stat().st_mode & 0o777) == oct(0o600)


def test_rotation_boundary_at_caller_log_max_bytes(monkeypatch):
    monkeypatch.setattr(hl, "CALLER_LOG_MAX_BYTES", 100)
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(parents=True, exist_ok=True)
    hl._append_log_line(b"x" * 100)  # size + len == cap: stay in the live file, do not rotate
    assert log_path().stat().st_size == 100
    assert not (d / "callers.jsonl.1").exists()
    hl._append_log_line(b"y")  # exactly one more byte past the cap: rotate first, then write
    assert (d / "callers.jsonl.1").read_bytes() == b"x" * 100
    assert log_path().read_bytes() == b"y"


def test_log_rotation_replaces_symlink_at_rotated_name_not_the_target(monkeypatch):
    monkeypatch.setattr(hl, "CALLER_LOG_MAX_BYTES", 100)
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(parents=True, exist_ok=True)
    target = d / "other.jsonl.1"
    target.write_text("keep-me\n")
    target.chmod(0o644)
    (d / "callers.jsonl.1").symlink_to(target)
    hl._append_log_line(b"x" * 100)
    hl._append_log_line(b"y")
    assert not (d / "callers.jsonl.1").is_symlink()
    assert (d / "callers.jsonl.1").read_bytes() == b"x" * 100
    assert target.read_text() == "keep-me\n"
    assert oct(target.stat().st_mode & 0o777) == oct(0o644)
    assert log_path().read_bytes() == b"y"


def test_existing_0400_callers_lock_is_repaired_to_0600():
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    lock = d / "callers.lock"
    lock.write_text("")
    lock.chmod(0o400)
    hl.log_event("bakery.sourflour.org", "/repair", "sent", status=200)
    assert oct(lock.stat().st_mode & 0o777) == oct(0o600)
    assert not lock.is_symlink()
    assert records()[0]["path"] == "/repair"
    assert records()[0]["outcome"] == "sent"


@pytest.mark.parametrize("mode", [0o200, 0o000])
def test_existing_callers_lock_lacking_owner_rw_is_repaired_to_0600(mode):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    lock = d / "callers.lock"
    lock.write_text("")
    lock.chmod(mode)
    hl.log_event("bakery.sourflour.org", "/repair", "sent", status=200)
    assert oct(lock.stat().st_mode & 0o777) == oct(0o600)
    assert not lock.is_symlink()
    assert records()[0]["path"] == "/repair"
    assert records()[0]["outcome"] == "sent"


@pytest.mark.parametrize("mode", [0o400, 0o200, 0o000])
def test_existing_callers_log_lacking_owner_rw_is_repaired_to_0600(mode):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    pth = d / "callers.jsonl"
    pth.write_text("")
    pth.chmod(mode)
    hl.log_event("bakery.sourflour.org", "/repair-log", "sent", status=200)
    assert oct(pth.stat().st_mode & 0o777) == oct(0o600)
    assert not pth.is_symlink()
    assert records()[0]["path"] == "/repair-log"


def test_symlinked_callers_lock_is_refused_not_followed(capsys):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    target = d / "other.lock"
    target.write_text("keep-me\n")
    target.chmod(0o644)
    (d / "callers.lock").symlink_to(target)
    sent = []
    out = hl.run_probe("bakery.sourflour.org", lambda: sent.append(1) or (200, {}, ""), path="/x")
    assert out[0] == 200 and sent == [1]
    assert (d / "callers.lock").is_symlink()
    assert target.read_text() == "keep-me\n"
    assert oct(target.stat().st_mode & 0o777) == oct(0o644)
    assert "could not write caller log" in capsys.readouterr().err
    assert not log_path().exists()
    assert not (d / "callers.jsonl.1").exists()


def test_existing_callers_log_is_chmod_0600_after_open():
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    p = d / "callers.jsonl"
    p.write_text("")
    p.chmod(0o644)
    hl.log_event("bakery.sourflour.org", "/", "sent", status=200)
    assert oct(p.stat().st_mode & 0o777) == oct(0o600)
    assert records()[0]["path"] == "/"


def test_callers_lock_is_0600_under_strict_umask():
    # umask 0277 would leave a 0600 create as 0400; the later O_RDWR open would then fail.
    d = Path(os.environ["HOST_LOCK_DIR"])
    old = os.umask(0o277)
    try:
        hl.log_event("bakery.sourflour.org", "/a", "sent", status=200)
        lock = d / "callers.lock"
        assert oct(lock.stat().st_mode & 0o777) == oct(0o600)
        hl.log_event("bakery.sourflour.org", "/b", "sent", status=200)
    finally:
        os.umask(old)
    assert [r["path"] for r in records()] == ["/a", "/b"]
    assert oct((d / "callers.lock").stat().st_mode & 0o777) == oct(0o600)
    assert oct((d / "callers.jsonl").stat().st_mode & 0o777) == oct(0o600)


def test_symlinked_callers_log_is_refused_not_followed(capsys):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    target = d / "other.jsonl"
    target.write_text("keep-me\n")
    (d / "callers.jsonl").symlink_to(target)
    sent = []
    out = hl.run_probe("bakery.sourflour.org", lambda: sent.append(1) or (200, {}, ""), path="/x")
    assert out[0] == 200 and sent == [1]
    assert (d / "callers.jsonl").is_symlink()
    assert target.read_text() == "keep-me\n"
    assert "could not write caller log" in capsys.readouterr().err
    assert not (d / "callers.jsonl.1").exists()


@pytest.mark.parametrize("name,kind", [
    ("callers.lock", "dir"),
    ("callers.lock", "fifo"),
    ("callers.jsonl", "dir"),
    ("callers.jsonl", "fifo"),
])
def test_non_regular_caller_log_path_is_refused_fast(name, kind, capsys):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    path = d / name
    if kind == "dir":
        path.mkdir()
    else:
        os.mkfifo(path, 0o600)
    sent = []

    def go():
        return hl.run_probe("bakery.sourflour.org", lambda: sent.append(1) or (200, {}, ""), path="/x")

    out = run_quickly(go)
    assert out[0] == 200 and sent == [1]
    if kind == "dir":
        assert path.is_dir()
    else:
        assert stat.S_ISFIFO(os.lstat(path).st_mode)
    assert "could not write caller log" in capsys.readouterr().err
    assert not (d / "callers.jsonl.1").exists()
    if name == "callers.jsonl":
        assert not path.is_symlink()


def test_after_first_busy_log_lock_later_writes_do_not_wait(monkeypatch, capsys):
    monkeypatch.setattr(hl, "CALLER_LOG_LOCK_WAIT_S", 0.4)
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    with open(d / "callers.lock", "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        t = time.monotonic()
        hl.log_event("bakery.sourflour.org", "/a", "sent", status=200)
        first = time.monotonic() - t
        assert first >= 0.35
        t = time.monotonic()
        hl.log_event("bakery.sourflour.org", "/b", "sent", status=200)
        hl.log_event("bakery.sourflour.org", "/c", "sent", status=200)
        later = time.monotonic() - t
        assert later < 0.25
    assert not log_path().exists()
    assert hl._log_lock_busy is True
    assert capsys.readouterr().err.count("could not write caller log") == 1


def test_log_lock_busy_resets_after_a_successful_acquire(monkeypatch, capsys):
    monkeypatch.setattr(hl, "CALLER_LOG_LOCK_WAIT_S", 0.4)
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    with open(d / "callers.lock", "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        hl.log_event("bakery.sourflour.org", "/a", "sent", status=200)
        assert hl._log_lock_busy is True
        fcntl.flock(fh, fcntl.LOCK_UN)
        hl.log_event("bakery.sourflour.org", "/b", "sent", status=200)
        assert hl._log_lock_busy is False
        assert records()[-1]["path"] == "/b"
        fcntl.flock(fh, fcntl.LOCK_EX)
        t = time.monotonic()
        hl.log_event("bakery.sourflour.org", "/c", "sent", status=200)
        waited = time.monotonic() - t
        assert waited >= 0.35  # the flag was cleared, so this drop waits again
        assert hl._log_lock_busy is True
    assert [r["path"] for r in records()] == ["/b"]
    # one warning per process, even though two lines were dropped
    assert capsys.readouterr().err.count("could not write caller log") == 1


WRITER = """
import os, sys
sys.path.insert(0, sys.argv[1])
import host_lock as hl
tag = sys.argv[2]
for i in range(int(sys.argv[3])):
    hl.log_event("platform.sourflour.org", "/" + "p" * 300 + str(i), "sent", status=200)
"""


def test_concurrent_writers_do_not_interleave_or_lose_lines():
    n, writers = 150, 4
    procs = [subprocess.Popen([sys.executable, "-c", WRITER, str(SCRIPTS), f"w{k}", str(n)],
                              env=child_env(HOST_LOCK_CALLER=f"w{k}")) for k in range(writers)]
    for p in procs:
        assert p.wait(60) == 0
    lines = log_path().read_text().splitlines()
    assert len(lines) == n * writers
    recs = [json.loads(ln) for ln in lines]  # a torn or merged line would not parse
    for k in range(writers):
        assert sum(1 for r in recs if r["caller"]["tag"] == f"w{k}") == n
    assert all(r["path"].startswith("/ppp") and r["outcome"] == "sent" for r in recs)


# ---- checklist 3: a failing log never stops a probe ----------------------------------------

def test_log_path_is_a_directory_probe_still_runs_and_window_still_opens(capsys, sandbox):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    (d / "callers.jsonl").mkdir()
    sent = []
    out = hl.run_probe("bakery.sourflour.org", lambda: sent.append(1) or (429, BLOCK, ""), path="/x")
    assert out[0] == 429 and sent == [1]
    st = hl._load()
    assert st["last_host_block"]["host"] == "bakery.sourflour.org" and st["quiet_until"] > T0
    err = capsys.readouterr().err
    assert err.count("could not write caller log") == 1  # warned once, not per event
    with pytest.raises(hl.QuietWindow):  # the lock still behaves: the window is honoured
        hl.run_probe("www.sourflour.org", answer(200, {}), path="/y")
    assert "could not write caller log" not in capsys.readouterr().err


def test_disk_full_on_log_write_probe_still_runs(monkeypatch, capsys):
    real_write = os.write

    def full(fd, data):
        if b'"outcome"' in data:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_write(fd, data)
    monkeypatch.setattr(hl.os, "write", full)
    assert hl.run_probe("bakery.sourflour.org", answer(200, {}), path="/")[0] == 200
    assert hl._load() != {}
    assert "could not write caller log (OSError" in capsys.readouterr().err


def test_log_lock_busy_drops_the_line_not_the_probe(monkeypatch):
    monkeypatch.setattr(hl, "CALLER_LOG_LOCK_WAIT_S", 0.1)
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    with open(d / "callers.lock", "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        t = time.monotonic()
        assert hl.run_probe("bakery.sourflour.org", answer(200, {}), path="/")[0] == 200
        assert time.monotonic() - t < 5
    assert records() == []


def test_unwritable_state_dir_exit_113_unchanged(fake_curl, tmp_path):
    parent = tmp_path / "nowrite"
    parent.mkdir()
    os.chmod(parent, 0o500)
    try:
        p, calls = fake_curl("-s", "https://bakery.sourflour.org/", HOST_LOCK_DIR=str(parent / "host-lock"))
    finally:
        os.chmod(parent, 0o700)
    assert p.returncode == hl.EXIT_LOCK_IO and calls == []


# ---- checklist 4: one shared IP group, and callers that must not stall ---------------------

def test_hosts_constant_is_the_whole_group():
    assert set(hl.HOSTS) == set(GROUP) and len(hl.HOSTS) == len(GROUP)


@pytest.mark.parametrize("setter", GROUP)
def test_window_set_by_any_host_applies_to_every_host(setter, sandbox):
    hl.run_probe(setter, answer(429, BLOCK), path="/")
    for other in GROUP:
        sent = []
        with pytest.raises(hl.QuietWindow):
            hl.run_probe(other, lambda: sent.append(1) or (200, {}, ""), path="/")
        assert sent == [], (setter, other)
    sandbox[0] += 301
    for other in GROUP:
        assert hl.run_probe(other, answer(200, {}), path="/")[0] == 200


def test_wrapper_victoriasf_block_makes_todo_crawler_skip_at_once(fake_curl):
    p, calls = fake_curl("-sS", "https://www.victoriasf.com/", FAKE_CURL_HEADERS="HTTP/1.1 429 Too Many Requests|Retry-After: 300")
    assert p.returncode == 0 and len(calls) == 1
    p, calls = fake_curl("-sS", "https://todo.sourflour.org/x", HOST_LOCK_CALLER="crawl")
    assert p.returncode == hl.EXIT_QUIET and len(calls) == 1 and p.elapsed < 10
    assert [(r["host"], r["outcome"], r["reason"]) for r in records()] == [
        ("www.victoriasf.com", "sent", ""), ("todo.sourflour.org", "skipped", "quiet")]


def test_shorter_wait_does_not_stall_a_caller_behind_a_busy_lock(sandbox):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    assert hl.DEFAULT_LOCK_WAIT_S == 120.0
    sent = []
    with open(d / "lock", "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        t = time.monotonic()
        with pytest.raises(hl.LockBusy):
            hl.run_probe("www.sourflour.org", lambda: sent.append(1) or (200, {}, ""), wait=0.2, path="/")
        assert time.monotonic() - t < 5
    assert sent == []
    assert [(r["outcome"], r["reason"]) for r in records()] == [("skipped", "busy")]


@pytest.mark.parametrize("form", (["--lock-wait", "0.3"], ["--lock-wait=0.3"]))
def test_wrapper_lock_wait_option_bounds_the_wait(fake_curl, form):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    with open(d / "lock", "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        p, calls = fake_curl(*form, "-s", "https://sourflour.org/", HOST_LOCK_WAIT_S="100")
    assert p.returncode == hl.EXIT_LOCK_BUSY, p.stderr
    assert calls == [] and p.elapsed < 15  # the option wins over HOST_LOCK_WAIT_S=100
    assert "--lock-wait" not in " ".join(calls)
    assert records()[-1]["reason"] == "busy" and records()[-1]["path"] == "/"


@pytest.mark.parametrize("bad", (["--lock-wait"], ["--lock-wait", "soon"], ["--lock-wait", "-1"],
                                 ["--lock-wait", "nan"], ["--lock-wait="]))
def test_wrapper_bad_lock_wait_is_usage_error(fake_curl, bad):
    p, calls = fake_curl(*bad, "-s", "https://sourflour.org/") if len(bad) != 1 or bad[0] != "--lock-wait" else fake_curl(*bad)
    assert p.returncode == 2 and calls == []
    assert "--lock-wait needs a number" in p.stderr


# ---- checklist 5: the caller tag cannot break the JSON line --------------------------------

def test_clean_tag_rules():
    assert hl.clean_tag("ok.Tag:1-2_3") == "ok.Tag:1-2_3"
    assert hl.clean_tag('a"b\nc d\\e\x00f') == "a_b_c_d_e_f"
    assert hl.clean_tag("x" * 500) == "x" * 64
    assert hl.clean_tag("\u00e9\u2028") == "__"
    assert hl.clean_tag(None) == "" and hl.clean_tag("") == ""


@pytest.mark.parametrize("raw", ['he said "hi"', "line1\nline2\r\n", '{"outcome":"sent","x":1}\n', "x" * 5000, "\u2028tab\t"])
def test_hostile_tag_gives_one_valid_line(raw, monkeypatch):
    monkeypatch.setenv("HOST_LOCK_CALLER", raw)
    hl.run_probe("bakery.sourflour.org", answer(200, {}), path="/")
    hl.run_probe("bakery.sourflour.org", answer(200, {}), path="/")
    lines = log_path().read_text().splitlines()
    assert len(lines) == 2  # no newline or carriage return got into the file
    for ln in lines:
        tag = json.loads(ln)["caller"]["tag"]
        assert tag == hl.clean_tag(raw) and len(tag) <= 64
        assert all(c.isalnum() and c.isascii() or c in "._:-" for c in tag)
        assert json.loads(ln)["outcome"] == "sent"


def test_hostile_path_and_response_headers_stay_one_line():
    hl.run_probe("bakery.sourflour.org", answer(429, {"Retry-After": "5\nfake: line", "copper-block-reason": '"}\n{'}),
                 path="/a\nb\u00e9" + "z" * 1000)
    lines = log_path().read_text().splitlines()
    assert len(lines) == 1
    r = json.loads(lines[0])
    assert len(r["path"]) <= 200 and "\n" not in r["retry_after"]


def test_logged_retry_after_field_is_capped():
    # M16: the retry_after field written to callers.jsonl is cut to 80 characters,
    # not only the checker's internal Retry-After wait cap (RETRY_AFTER_CAP).
    raw = "9" * 200
    hl.log_event("bakery.sourflour.org", "/", "sent", status=429, headers={"Retry-After": raw})
    (r,) = records()
    assert r["retry_after"] == "9" * 80
    assert len(r["retry_after"]) == 80
    text = log_path().read_text()
    assert raw not in text
    assert "9" * 81 not in text
