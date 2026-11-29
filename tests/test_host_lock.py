"""Tests for scripts/host_lock.py and scripts/host_curl.sh. Offline: fake clock, fake curl on PATH.

Run: pytest tests/test_host_lock.py. Never touches a live site; state lives under tmp_path only.
"""
import errno
import json
import os
import stat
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
from tests.host_lock_env import child_env  # noqa: E402

T0 = 1_800_000_000.0
BLOCK = {"Retry-After": "300", "copper-block-reason": "OverClassSpam"}


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """Own state dir, no min gap, fake clock, and a fresh fail-closed flag."""
    # HOST_LOCK_DIR (under tmp_path) comes from the autouse fixture in tests/conftest.py.
    assert os.environ["HOST_LOCK_DIR"].startswith(str(tmp_path.parent) + os.sep)
    monkeypatch.setenv("HOST_LOCK_MIN_GAP_S", "0")
    clock = [T0]
    monkeypatch.setattr(hl, "now", lambda: clock[0])
    monkeypatch.setattr(hl, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(hl, "_state_unusable", False)
    return clock


def answer(status, headers):
    return lambda: (status, headers, "body")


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


def test_constants():
    assert hl.QUIET_WINDOW_CAP_S == 900.0
    assert hl.DEFAULT_MIN_GAP_S == 2.0
    assert hl.DEFAULT_LOCK_WAIT_S == 120.0
    assert hl.EXIT_CURL_TIMEOUT == 124
    assert hl.DEFAULT_CURL_MAX_TIME_S == 60
    assert hl.DEFAULT_CURL_TIMEOUT_S == 90.0
    assert hl.DEFAULT_RETRY_AFTER_S == 300.0
    # conftest points DEFAULT_DIR into tmp_path for every test; the shipped value is in the source.
    assert 'DEFAULT_DIR = "/workspace/hello-db-status/host-lock"' in (SCRIPTS / "host_lock.py").read_text()
    assert set(hl.HOSTS) == {"platform.sourflour.org", "bakery.sourflour.org", "staging.sourflour.org",
                             "sourflour.org", "www.sourflour.org", "todo.sourflour.org",
                             "victoriasf.com", "www.victoriasf.com"}
    assert (hl.EXIT_QUIET, hl.EXIT_LOCK_BUSY, hl.EXIT_LOCK_IO, hl.EXIT_CURL_EXEC) == (110, 111, 113, 127)
    assert hl.EXIT_CURL_TIMEOUT != 77  # 77 is curl's own bad-CA-cert code and must pass through
    assert hl.SET_AT_SKEW_S == 5.0


def test_defaults_with_env_unset(monkeypatch):
    for k in ("HOST_LOCK_DIR", "HOST_LOCK_MIN_GAP_S", "HOST_LOCK_WAIT_S", "HOST_CURL_TIMEOUT_S"):
        monkeypatch.delenv(k, raising=False)
    assert hl.state_dir() == hl.DEFAULT_DIR  # with HOST_LOCK_DIR unset, the default (tmp under conftest)
    assert "iso-status" in hl.DEFAULT_DIR and not hl.DEFAULT_DIR.startswith("/workspace/hello-db-status")
    assert os.path.isabs(hl.state_dir())
    assert hl.min_gap() == 2.0
    assert hl.lock_wait() == 120.0
    assert hl.curl_timeout() == 90.0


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


def test_future_set_at_on_load_path_is_dropped_as_corrupt(sandbox, capsys):
    os.makedirs(os.environ["HOST_LOCK_DIR"])
    hl._save({"quiet_until": T0 + 10 ** 9, "quiet_set_at": T0 + 10 ** 8, "quiet_reason": "hand edit"})
    assert hl.quiet_until() == 0.0  # read from state.json, not passed in
    assert hl.quiet_message() == ""
    err = capsys.readouterr().err
    assert "dropped quiet window" in err
    assert "quiet_set_at is in the future" in err
    st = hl._load()
    assert "quiet_until" not in st and "quiet_set_at" not in st
    note = st["corrupt_quiet_dropped"]
    assert note["quiet_set_at"] == T0 + 10 ** 8
    assert note["quiet_reason"] == "hand edit"
    sent = []
    assert hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))[0] == 200
    assert sent == [1]  # the bad window no longer blocks probes
    capsys.readouterr()
    assert hl.quiet_until() == 0.0
    assert "dropped quiet window" not in capsys.readouterr().err  # already repaired on disk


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


def test_state_dir_and_file_modes(monkeypatch):
    d = os.environ["HOST_LOCK_DIR"]
    old = os.umask(0o022)
    try:
        hl.run_probe("platform.sourflour.org", answer(200, {}))
    finally:
        os.umask(old)
    assert os.stat(d).st_mode & 0o777 == 0o700
    assert os.stat(os.path.join(d, "state.json")).st_mode & 0o777 == 0o600
    assert os.stat(os.path.join(d, "lock")).st_mode & 0o777 == 0o600
    os.chmod(d, 0o755)  # an existing, too open dir is tightened on the next probe
    hl.run_probe("platform.sourflour.org", answer(200, {}))
    assert os.stat(d).st_mode & 0o777 == 0o700


TWO_PROC = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
import host_lock
def fn():
    with open(sys.argv[2], "a") as f:
        print(repr(time.time()), file=f)
    time.sleep(0.05)
    return 200, {}, ""
host_lock.run_probe(sys.argv[3], fn)
"""


def test_gap_holds_across_two_real_processes(tmp_path, monkeypatch):
    monkeypatch.setenv("HOST_LOCK_MIN_GAP_S", "1.0")
    log = tmp_path / "starts.txt"
    procs = [subprocess.Popen([sys.executable, "-c", TWO_PROC, str(SCRIPTS), str(log), h], env=child_env())
             for h in ("platform.sourflour.org", "bakery.sourflour.org")]
    for p in procs:
        assert p.wait(30) == 0
    starts = sorted(float(x) for x in log.read_text().split())
    assert len(starts) == 2
    assert starts[1] - starts[0] >= 1.0  # the gap comes from state.json, shared by both processes


def test_unwritable_state_dir_raises_host_lock_io_error(tmp_path, monkeypatch):
    parent = tmp_path / "nowrite"
    parent.mkdir()
    monkeypatch.setenv("HOST_LOCK_DIR", str(parent / "host-lock"))
    os.chmod(parent, 0o500)
    try:
        with pytest.raises(hl.HostLockIOError, match="host lock state unusable") as e:
            hl.run_probe("platform.sourflour.org", answer(200, {}))
        assert "PermissionError" in str(e.value) or "Errno 13" in str(e.value) or "Permission denied" in str(e.value)
    finally:
        os.chmod(parent, 0o700)


def test_lock_busy_when_held(monkeypatch):
    import fcntl
    monkeypatch.setenv("HOST_LOCK_WAIT_S", "0.2")
    d = os.environ["HOST_LOCK_DIR"]
    os.makedirs(d)
    with open(os.path.join(d, "lock"), "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        with pytest.raises(hl.LockBusy):
            hl.run_probe("platform.sourflour.org", answer(200, {}))


def test_symlinked_probe_lock_is_refused_not_followed():
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    target = d / "other-probe-lock"
    target.write_text("keep-me\n")
    target.chmod(0o644)
    (d / "lock").symlink_to(target)
    sent = []
    with pytest.raises(hl.HostLockIOError, match="host lock state unusable") as e:
        hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))
    assert isinstance(e.value.__cause__, hl.NotRegularFile)
    assert "lock is a symlink" in str(e.value)
    assert sent == []
    assert (d / "lock").is_symlink()
    assert target.read_text() == "keep-me\n"
    assert oct(target.stat().st_mode & 0o777) == oct(0o644)


def test_existing_0400_probe_lock_is_repaired_to_0600_and_still_works():
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    lock = d / "lock"
    lock.write_text("")
    lock.chmod(0o400)
    sent = []
    assert hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))[0] == 200
    assert sent == [1]
    assert oct(lock.stat().st_mode & 0o777) == oct(0o600)
    assert not lock.is_symlink()
    assert hl.run_probe("bakery.sourflour.org", answer(200, {}))[0] == 200


@pytest.mark.parametrize("mode", [0o200, 0o000])
def test_existing_probe_lock_lacking_owner_rw_is_repaired_to_0600(mode):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    lock = d / "lock"
    lock.write_text("")
    lock.chmod(mode)
    sent = []
    assert hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))[0] == 200
    assert sent == [1]
    assert oct(lock.stat().st_mode & 0o777) == oct(0o600)
    assert not lock.is_symlink()


def test_fresh_probe_lock_is_0600():
    d = Path(os.environ["HOST_LOCK_DIR"])
    old = os.umask(0o277)
    try:
        hl.run_probe("platform.sourflour.org", answer(200, {}))
    finally:
        os.umask(old)
    lock = d / "lock"
    assert lock.is_file() and not lock.is_symlink()
    assert oct(lock.stat().st_mode & 0o777) == oct(0o600)


def test_symlinked_state_json_fails_closed_not_followed():
    # Low 1 on 747b289: a symlink at state.json used to read as empty, which dropped an open
    # quiet window and let the probe out. It now fails closed like the lock (exit 113 path).
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    target = d / "other-state.json"
    target.write_text(json.dumps({
        "quiet_until": T0 + 300,
        "quiet_set_at": T0,
        "quiet_reason": "should-not-load",
    }))
    target.chmod(0o644)
    (d / "state.json").symlink_to(target)
    with pytest.raises(hl.StateNotRegularError):
        hl._load()
    sent = []
    with pytest.raises(hl.HostLockIOError):
        hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))
    assert sent == []
    assert hl.main(["status"]) == hl.EXIT_LOCK_IO
    # Nothing followed, nothing replaced: the symlink and its target are untouched.
    assert (d / "state.json").is_symlink()
    assert "should-not-load" in target.read_text()
    assert oct(target.stat().st_mode & 0o777) == oct(0o644)


def test_non_regular_state_json_fails_closed():
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    (d / "state.json").mkdir()
    with pytest.raises(hl.StateNotRegularError):
        hl._load()
    sent = []
    with pytest.raises(hl.HostLockIOError):
        hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))
    assert sent == []
    assert (d / "state.json").is_dir()


def test_symlinked_state_tmp_is_not_written_through():
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    target = d / "other-tmp"
    target.write_text("keep-me\n")
    target.chmod(0o644)
    (d / "state.json.tmp").symlink_to(target)
    hl._save({"ok": 1})
    assert target.read_text() == "keep-me\n"
    assert oct(target.stat().st_mode & 0o777) == oct(0o644)
    assert (d / "state.json").is_file() and not (d / "state.json").is_symlink()
    assert json.loads((d / "state.json").read_text()) == {"ok": 1}
    assert not (d / "state.json.tmp").exists()


def test_save_replaces_symlinked_state_json_and_does_not_write_through():
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    target = d / "other-state.json"
    target.write_text("keep-me\n")
    target.chmod(0o644)
    (d / "state.json").symlink_to(target)
    hl._save({"ok": 1})
    assert target.read_text() == "keep-me\n"
    assert oct(target.stat().st_mode & 0o777) == oct(0o644)
    assert (d / "state.json").is_file() and not (d / "state.json").is_symlink()
    assert json.loads((d / "state.json").read_text()) == {"ok": 1}


def test_symlinked_state_dir_is_refused_not_chmodd():
    d = Path(os.environ["HOST_LOCK_DIR"])
    target = d.parent / "other-state-dir"
    target.mkdir(mode=0o755)
    (target / "marker").write_text("keep-me\n")
    d.symlink_to(target)
    sent = []
    with pytest.raises(hl.HostLockIOError, match="host lock state unusable") as e:
        hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))
    assert isinstance(e.value.__cause__, hl.NotRegularFile)
    assert "is a symlink" in str(e.value)
    assert sent == []
    assert d.is_symlink()
    assert oct(target.stat().st_mode & 0o777) == oct(0o755)
    assert (target / "marker").read_text() == "keep-me\n"
    assert list(p.name for p in target.iterdir()) == ["marker"]
    assert hl.main(["status"]) == hl.EXIT_LOCK_IO == 113


@pytest.mark.parametrize("kind", ["dir", "fifo"])
def test_non_regular_probe_lock_is_refused_fast(kind):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    path = d / "lock"
    if kind == "dir":
        path.mkdir()
    else:
        os.mkfifo(path, 0o600)
    sent = []

    def go():
        return hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))

    with pytest.raises(hl.HostLockIOError, match="host lock state unusable") as e:
        run_quickly(go)
    assert "is not a regular file" in str(e.value)
    assert sent == []
    if kind == "dir":
        assert path.is_dir()
    else:
        assert stat.S_ISFIFO(os.lstat(path).st_mode)


@pytest.mark.parametrize("kind", ["fifo"])
def test_fifo_state_json_fails_closed_not_blocked(kind):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    path = d / "state.json"
    os.mkfifo(path, 0o600)
    with pytest.raises(hl.StateNotRegularError):
        run_quickly(hl._load)
    sent = []
    with pytest.raises(hl.HostLockIOError):
        run_quickly(lambda: hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, "")))
    assert sent == []
    assert stat.S_ISFIFO(os.lstat(path).st_mode)


def test_state_json_swapped_to_fifo_after_lstat_fails_closed_not_blocked(monkeypatch):
    # The open is O_NONBLOCK plus an fstat S_ISREG check, so a swap after the lstat check
    # neither blocks on a FIFO nor reads it as state.
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    path = d / "state.json"
    os.mkfifo(path, 0o600)
    real_stat = hl.os.stat

    def regular_stat(p, *a, **k):
        r = real_stat(p, *a, **k)
        if p == "state.json":
            return os.stat_result((stat.S_IFREG | 0o600,) + tuple(r)[1:])
        return r
    monkeypatch.setattr(hl.os, "stat", regular_stat)
    with pytest.raises(hl.StateNotRegularError):
        run_quickly(hl._load)


def test_state_json_swapped_to_symlink_after_lstat_fails_closed(monkeypatch):
    # The lstat check passes, then state.json is a symlink by the open: O_NOFOLLOW gives ELOOP,
    # which must fail closed (StateNotRegularError), not read as an empty state.
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    target = d / "other-state.json"
    target.write_text(json.dumps({"quiet_reason": "should-not-load"}))
    (d / "state.json").symlink_to(target)
    real_stat = hl.os.stat

    def regular_stat(p, *a, **k):
        r = real_stat(p, *a, **k)
        if p == "state.json":
            return os.stat_result((stat.S_IFREG | 0o600,) + tuple(r)[1:])
        return r
    monkeypatch.setattr(hl.os, "stat", regular_stat)
    with pytest.raises(hl.StateNotRegularError) as e:
        hl._load()
    assert getattr(e.value.__cause__, "errno", None) == errno.ELOOP


def test_corrupt_json_state_is_empty_plus_a_corrupt_marker(sandbox, capsys):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    (d / "state.json").write_text("{not json")
    st = hl._load()
    assert st == {hl.STATE_CORRUPT_KEY: {"at": T0, "problem": "corrupt JSON"}}
    assert "refused probes capped" in capsys.readouterr().err
    (d / "state.json").write_text("[1, 2]")
    assert hl._load()[hl.STATE_CORRUPT_KEY]["problem"] == "not a JSON object"


def test_open_nofollow_still_refuses_symlink_when_lstat_passes(monkeypatch):
    def pass_lstat(path):
        try:
            return os.lstat(path)
        except FileNotFoundError:
            return None

    monkeypatch.setattr(hl, "_lstat_regular", pass_lstat)
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    target = d / "other-probe-lock"
    target.write_text("keep-me\n")
    target.chmod(0o644)
    (d / "lock").symlink_to(target)
    sent = []
    with pytest.raises(hl.HostLockIOError, match="host lock state unusable") as e:
        hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))
    cause = e.value.__cause__
    assert cause is not None and getattr(cause, "errno", None) == errno.ELOOP
    assert sent == []
    assert (d / "lock").is_symlink()
    assert target.read_text() == "keep-me\n"
    assert oct(target.stat().st_mode & 0o777) == oct(0o644)


def test_lstat_still_refuses_symlink_when_open_follows(monkeypatch):
    real_open = hl.os.open

    def following_open(path, flags, mode=0o777, **kw):
        return real_open(path, flags & ~os.O_NOFOLLOW, mode, **kw)

    monkeypatch.setattr(hl.os, "open", following_open)
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    target = d / "other-probe-lock"
    target.write_text("keep-me\n")
    target.chmod(0o644)
    (d / "lock").symlink_to(target)
    sent = []
    with pytest.raises(hl.HostLockIOError, match="host lock state unusable") as e:
        hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))
    assert isinstance(e.value.__cause__, hl.NotRegularFile)
    assert "lock is a symlink" in str(e.value)
    assert sent == []
    assert (d / "lock").is_symlink()
    assert target.read_text() == "keep-me\n"
    assert oct(target.stat().st_mode & 0o777) == oct(0o644)


def test_repair_does_not_follow_symlink_when_lstat_is_bypassed(monkeypatch):
    real = hl._lstat_regular

    def fake_lstat(path):
        if Path(path).name == "lock":
            class Fake:
                st_mode = stat.S_IFREG | 0o400
                st_uid = os.geteuid()
            return Fake()
        return real(path)

    monkeypatch.setattr(hl, "_lstat_regular", fake_lstat)
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    target = d / "other-probe-lock"
    target.write_text("keep-me\n")
    target.chmod(0o400)
    (d / "lock").symlink_to(target)
    sent = []
    with pytest.raises(hl.HostLockIOError, match="host lock state unusable"):
        hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))
    assert sent == []
    assert (d / "lock").is_symlink()
    assert target.read_text() == "keep-me\n"
    assert oct(target.stat().st_mode & 0o777) == oct(0o400)


# ---- scripts/host_curl.sh with a fake curl on PATH ----

FAKE_CURL = r"""#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
if os.environ.get("FAKE_CURL_COUNTER"):
    with open(os.environ["FAKE_CURL_COUNTER"], "a") as cf:
        cf.write("1\n")
with open(os.environ["FAKE_CURL_LOG"], "a") as f:
    f.write(" ".join(args) + "\n")
hdr = args[args.index("-D") + 1]
import time
time.sleep(float(os.environ.get("FAKE_CURL_SLEEP", "0")))
with open(hdr, "w") as f:
    f.write(os.environ["FAKE_CURL_HEADERS"].replace("|", "\r\n") + "\r\n\r\n")
sys.exit(int(os.environ.get("FAKE_CURL_EXIT", "0")))
"""


@pytest.fixture
def fake_curl(tmp_path):
    b = tmp_path / "bin"
    b.mkdir()
    c = b / "curl"
    c.write_text(FAKE_CURL)
    c.chmod(0o755)
    log = tmp_path / "curl.log"

    def run(headers, *args, **extra_env):
        env = child_env(PATH=f"{b}:{os.environ['PATH']}", FAKE_CURL_LOG=str(log),
                        FAKE_CURL_HEADERS=headers, PYTHON=sys.executable)
        env.pop("HOST_CURL_BIN", None)
        env.update(extra_env)
        p = subprocess.run(["bash", str(SCRIPTS / "host_curl.sh"), *args],
                           capture_output=True, text=True, env=env, timeout=60)
        calls = log.read_text().splitlines() if log.exists() else []
        return p, calls
    return run


def test_wrapper_records_block_then_skips_with_exit_110(fake_curl):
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
    assert p.returncode == hl.EXIT_QUIET == 110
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
    for bad in (["-D", "/tmp/x"], ["-sSD", "/tmp/x"], ["-D/tmp/x"], ["-sD/tmp/x"],
                ["--dump-header", "/tmp/x"], ["--dump-header=/tmp/x"]):
        p, calls = fake_curl("HTTP/1.1 200 OK", *bad, "https://bakery.sourflour.org/")
        assert p.returncode == 2 and calls == [], bad
        assert "-D/--dump-header" in p.stderr
    p, calls = fake_curl("HTTP/1.1 200 OK", "-sS", "-H", "X-Debug: 1", "https://bakery.sourflour.org/")
    assert p.returncode == 0 and len(calls) == 1  # a D inside a value is not an option


def test_wrapper_adds_max_time_only_when_missing(fake_curl):
    p, calls = fake_curl("HTTP/1.1 200 OK", "-s", "https://bakery.sourflour.org/")
    assert p.returncode == 0
    assert "--max-time 60" in calls[-1]
    for given in (["-m", "5"], ["-sm5"], ["--max-time", "5"], ["--max-time=5"]):
        p, calls = fake_curl("HTTP/1.1 200 OK", *given, "https://bakery.sourflour.org/")
        assert p.returncode == 0
        assert "--max-time 60" not in calls[-1], given


def test_wrapper_lock_busy_exit_111(fake_curl):
    import fcntl
    d = os.environ["HOST_LOCK_DIR"]
    os.makedirs(d)
    with open(os.path.join(d, "lock"), "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        p, calls = fake_curl("HTTP/1.1 200 OK", "-s", "https://bakery.sourflour.org/", HOST_LOCK_WAIT_S="0.3")
    assert p.returncode == hl.EXIT_LOCK_BUSY == 111
    assert calls == []
    assert "host lock busy" in p.stderr


def test_wrapper_curl_timeout_exit_124_and_lock_released(fake_curl):
    t = time.monotonic()
    p, calls = fake_curl("HTTP/1.1 200 OK", "-s", "https://bakery.sourflour.org/",
                         FAKE_CURL_SLEEP="20", HOST_CURL_TIMEOUT_S="0.5")
    assert p.returncode == hl.EXIT_CURL_TIMEOUT == 124, p.stderr
    assert time.monotonic() - t < 15
    assert "was killed" in p.stderr
    with open(os.path.join(os.environ["HOST_LOCK_DIR"], "state.json")) as f:
        assert json.load(f)["last_curl_timeout"]["host"] == "bakery.sourflour.org"
    p, calls = fake_curl("HTTP/1.1 200 OK", "-s", "https://bakery.sourflour.org/", HOST_LOCK_WAIT_S="1")
    assert p.returncode == 0, p.stderr  # the lock was released after the kill



def test_wrapper_passes_through_curl_exit_77_not_as_timeout(fake_curl):
    p, calls = fake_curl("HTTP/1.1 200 OK", "-s", "https://bakery.sourflour.org/", FAKE_CURL_EXIT="77")
    assert p.returncode == 77, p.stderr
    assert p.returncode != hl.EXIT_CURL_TIMEOUT
    assert hl.EXIT_CURL_TIMEOUT == 124
    assert len(calls) == 1
    assert "was killed" not in p.stderr
    st_path = os.path.join(os.environ["HOST_LOCK_DIR"], "state.json")
    if os.path.exists(st_path):
        with open(st_path) as f:
            st = json.load(f)
        assert "last_curl_timeout" not in st


def test_wrapper_unwritable_state_dir_exits_113(fake_curl, tmp_path, monkeypatch):
    parent = tmp_path / "nowrite-curl"
    parent.mkdir()
    monkeypatch.setenv("HOST_LOCK_DIR", str(parent / "host-lock"))
    os.chmod(parent, 0o500)
    try:
        p, calls = fake_curl("HTTP/1.1 200 OK", "-s", "https://bakery.sourflour.org/")
    finally:
        os.chmod(parent, 0o700)
    assert p.returncode == hl.EXIT_LOCK_IO == 113, p.stderr
    assert calls == []
    assert "host lock state unusable" in p.stderr or "host_curl:" in p.stderr


def test_failed_save_fails_closed_for_three_later_probes(monkeypatch, capsys):
    # The finally _try_save (last_probe_end) is allowed to succeed; the later _save after
    # note_response is the one that fails, so the 429 window is not stored. That path must
    # still mark the state unusable, or later probes would go out with no window and no gap.
    sent = []
    n = [0]
    real_save = hl._save

    def flaky_save(st):
        n[0] += 1
        if n[0] == 1:
            return real_save(st)
        raise OSError("disk full")

    monkeypatch.setattr(hl, "_save", flaky_save)
    out = hl.run_probe("platform.sourflour.org", lambda: sent.append(hl.now()) or (429, BLOCK, ""))
    assert out[0] == 429
    assert sent == [T0]  # the probe that already ran is still returned
    err = capsys.readouterr().err
    assert "could not write state" in err
    for _ in range(3):
        with pytest.raises(hl.HostLockIOError, match="earlier save failed") as e:
            hl.run_probe("bakery.sourflour.org", lambda: sent.append(hl.now()) or (200, {}, ""))
        assert "state unusable" in str(e.value)
    assert sent == [T0]  # no later probe is sent, even 3 in a row
    assert n[0] >= 2  # first save ran, the failing save after note_response ran too


def test_set_at_3s_ahead_is_kept(sandbox):
    os.makedirs(os.environ["HOST_LOCK_DIR"])
    hl._save({"quiet_until": T0 + 300, "quiet_set_at": T0 + 3, "quiet_reason": "clock skew"})
    assert hl.quiet_until() == T0 + 300
    st = hl._load()
    assert st["quiet_set_at"] == T0 + 3
    assert "corrupt_quiet_dropped" not in st
    sent = []
    with pytest.raises(hl.QuietWindow):
        hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))
    assert sent == []  # a 3 s skew does not drop the window


def test_set_at_10s_ahead_is_dropped(sandbox, capsys):
    os.makedirs(os.environ["HOST_LOCK_DIR"])
    hl._save({"quiet_until": T0 + 300, "quiet_set_at": T0 + 10, "quiet_reason": "clock skew"})
    assert hl.quiet_until() == 0.0
    err = capsys.readouterr().err
    assert "dropped quiet window" in err
    st = hl._load()
    assert "quiet_until" not in st and "quiet_set_at" not in st
    assert st["corrupt_quiet_dropped"]["quiet_set_at"] == T0 + 10
    sent = []
    assert hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))[0] == 200
    assert sent == [1]


def test_status_on_unusable_dir_exits_113(tmp_path, monkeypatch, capsys):
    not_a_dir = tmp_path / "not-a-dir"
    not_a_dir.write_text("x")
    monkeypatch.setenv("HOST_LOCK_DIR", str(not_a_dir))
    assert hl.main(["status"]) == hl.EXIT_LOCK_IO == 113
    captured = capsys.readouterr()
    assert "no quiet window open" not in captured.out
    assert "cannot read status" in captured.err
    assert "host lock state unusable" in captured.err


def test_status_missing_dir_is_no_window_exit_0(capsys):
    assert not os.path.exists(os.environ["HOST_LOCK_DIR"])
    assert hl.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "no quiet window open" in out


def test_wrapper_curl_bin_cannot_execute_exits_127(fake_curl, tmp_path):
    bad = tmp_path / "not-executable-curl"
    bad.write_text("#!/bin/sh\necho no\n")
    bad.chmod(0o644)
    p, calls = fake_curl("HTTP/1.1 200 OK", "-s", "https://bakery.sourflour.org/",
                         HOST_CURL_BIN=str(bad))
    assert p.returncode == hl.EXIT_CURL_EXEC == 127, p.stderr
    assert "could not execute curl" in p.stderr
    assert "state unusable" not in p.stderr
    assert calls == []


def test_wrapper_missing_curl_bin_exits_127(fake_curl, tmp_path):
    missing = tmp_path / "missing-curl"
    p, calls = fake_curl("HTTP/1.1 200 OK", "-s", "https://bakery.sourflour.org/",
                         HOST_CURL_BIN=str(missing))
    assert p.returncode == hl.EXIT_CURL_EXEC == 127, p.stderr
    assert "could not execute curl" in p.stderr or "curl not found" in p.stderr
    assert "state unusable" not in p.stderr
    assert calls == []


def test_wrapper_tmp_is_dir_exits_113_on_three_separate_calls_and_sends_nothing(fake_curl, tmp_path):
    d = os.environ["HOST_LOCK_DIR"]
    os.makedirs(d, exist_ok=True)
    os.makedirs(os.path.join(d, "state.json.tmp"))
    counter = tmp_path / "sent.count"
    for i in range(3):
        p, calls = fake_curl("HTTP/1.1 200 OK", "-s", "https://bakery.sourflour.org/",
                             FAKE_CURL_COUNTER=str(counter))
        assert p.returncode == hl.EXIT_LOCK_IO == 113, (i, p.returncode, p.stderr)
        assert "state unusable" in p.stderr, p.stderr
        assert calls == []
        assert not counter.exists()


def test_first_probe_not_sent_when_state_tmp_is_a_directory():
    d = os.environ["HOST_LOCK_DIR"]
    os.makedirs(d, exist_ok=True)
    os.makedirs(os.path.join(d, "state.json.tmp"))
    sent = []
    with pytest.raises(hl.HostLockIOError, match="state unusable"):
        hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))
    assert sent == []


def test_curl_not_found_via_which_exits_127(monkeypatch, capsys):
    monkeypatch.delenv("HOST_CURL_BIN", raising=False)
    monkeypatch.setattr(hl.shutil, "which", lambda _name: None)
    rc = hl.main(["curl", "-s", "https://bakery.sourflour.org/"])
    assert rc == hl.EXIT_CURL_EXEC == 127
    err = capsys.readouterr().err
    assert "curl not found" in err
    assert "could not execute" not in err
    assert "state unusable" not in err


def test_set_at_exactly_5s_ahead_is_kept(sandbox):
    os.makedirs(os.environ["HOST_LOCK_DIR"])
    hl._save({"quiet_until": T0 + 300, "quiet_set_at": T0 + 5.0, "quiet_reason": "edge"})
    assert hl.SET_AT_SKEW_S == 5.0
    assert hl.quiet_until() == T0 + 300
    st = hl._load()
    assert st["quiet_set_at"] == T0 + 5.0
    assert "corrupt_quiet_dropped" not in st
    sent = []
    with pytest.raises(hl.QuietWindow):
        hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))
    assert sent == []


def test_set_at_just_over_5s_ahead_is_dropped(sandbox, capsys):
    os.makedirs(os.environ["HOST_LOCK_DIR"])
    hl._save({"quiet_until": T0 + 300, "quiet_set_at": T0 + 5.001, "quiet_reason": "edge"})
    assert hl.SET_AT_SKEW_S == 5.0
    assert hl.quiet_until() == 0.0
    err = capsys.readouterr().err
    assert "dropped quiet window" in err
    st = hl._load()
    assert "quiet_until" not in st and "quiet_set_at" not in st
    assert st["corrupt_quiet_dropped"]["quiet_set_at"] == pytest.approx(T0 + 5.001)
    sent = []
    assert hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))[0] == 200
    assert sent == [1]


def test_refused_probes_last_is_per_host_and_capped(sandbox):
    assert hl.REFUSED_PROBES_CAP_S == 3600.0
    assert hl.refused_probes_last("platform.example") == 0.0
    assert hl.refused_probes_check("platform.example") == (False, "")
    res = hl.reserve_refused_probes("Platform.Example")
    assert res.ok and res.at == T0 and res.prev is None and res.host == "platform.example"
    assert hl.refused_probes_last("platform.example") == T0
    assert hl.refused_probes_check("platform.example") == (True, hl.refused_cap_text(T0))
    assert hl.refused_probes_last("other.example") == 0.0
    sandbox[0] = T0 + 3599
    assert hl.refused_probes_check("platform.example")[0] is True
    again = hl.reserve_refused_probes("platform.example")
    assert not again.ok and again.reason == hl.refused_cap_text(T0)
    sandbox[0] = T0 + 3600
    assert hl.refused_probes_check("platform.example") == (False, "")
    assert hl.reserve_refused_probes("platform.example").ok
    st = hl._load()
    assert st[hl.REFUSED_PROBES_LAST_KEY]["platform.example"] == T0 + 3600


def test_absent_state_is_the_only_uncapped_first_run(sandbox):
    # No state dir and no state.json: first run, not capped.
    assert not Path(os.environ["HOST_LOCK_DIR"]).exists()
    assert hl.refused_probes_check("platform.example") == (False, "")
    Path(os.environ["HOST_LOCK_DIR"]).mkdir(mode=0o700)
    assert hl.refused_probes_check("platform.example") == (False, "")
    assert hl.reserve_refused_probes("platform.example").ok


@pytest.mark.parametrize("delta", [1, 60, 3599, 3600])
def test_refused_probes_future_within_cap_is_capped(sandbox, delta):
    hl._save({hl.REFUSED_PROBES_LAST_KEY: {"platform.example": T0 + delta}})
    capped, reason = hl.refused_probes_check("platform.example")
    assert capped and reason == hl.refused_cap_text(T0 + delta)
    res = hl.reserve_refused_probes("platform.example")
    assert not res.ok
    # A capped check writes nothing for a sane future value.
    assert hl._load()[hl.REFUSED_PROBES_LAST_KEY]["platform.example"] == T0 + delta


@pytest.mark.parametrize("delta", [3600.5, 86400, 10 ** 9])
def test_refused_probes_far_future_is_corrupt_capped_and_repaired_to_now(sandbox, delta):
    hl._save({hl.REFUSED_PROBES_LAST_KEY: {"platform.example": T0 + delta, "other.example": T0 - 10}})
    capped, reason = hl.refused_probes_check("platform.example")
    assert capped and "far in the future" in reason
    res = hl.reserve_refused_probes("platform.example")
    assert not res.ok and "treated as corrupt" in res.reason
    last = hl._load()[hl.REFUSED_PROBES_LAST_KEY]
    assert last == {"platform.example": T0, "other.example": T0 - 10}  # rewritten to now, other host kept
    sandbox[0] = T0 + 3599
    assert not hl.reserve_refused_probes("platform.example").ok
    sandbox[0] = T0 + 3600
    assert hl.reserve_refused_probes("platform.example").ok  # the cap clears 60 minutes later


@pytest.mark.parametrize("bad", ["x", None, True, -5, 0, float("nan"), [1], {"a": 1}])
def test_refused_probes_bad_host_value_is_corrupt_and_capped(sandbox, bad):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    (d / "state.json").write_text(json.dumps({hl.REFUSED_PROBES_LAST_KEY: {"platform.example": bad}}))
    capped, reason = hl.refused_probes_check("platform.example")
    assert capped and "is corrupt" in reason
    res = hl.reserve_refused_probes("platform.example")
    assert not res.ok and "fail closed" in res.reason
    assert hl._load()[hl.REFUSED_PROBES_LAST_KEY]["platform.example"] == T0


@pytest.mark.parametrize("bad", [[], "x", 5, True])
def test_refused_probes_map_not_an_object_caps_every_host(sandbox, bad):
    hl._save({hl.REFUSED_PROBES_LAST_KEY: bad})
    for host in ("platform.example", "other.example"):
        capped, reason = hl.refused_probes_check(host)
        assert capped and "is corrupt" in reason
    assert not hl.reserve_refused_probes("platform.example").ok
    st = hl._load()
    assert st[hl.REFUSED_PROBES_LAST_KEY] == {}
    assert st[hl.STATE_CORRUPT_KEY]["at"] == T0
    assert hl.refused_probes_check("other.example")[0] is True  # the marker caps all hosts
    sandbox[0] = T0 + 3600
    assert hl.reserve_refused_probes("other.example").ok


def test_corrupt_state_json_caps_refused_probes_for_60_minutes(sandbox):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    (d / "state.json").write_text("{corrupt")
    capped, reason = hl.refused_probes_check("platform.example")
    assert capped and "was corrupt (corrupt JSON)" in reason
    res = hl.reserve_refused_probes("platform.example")
    assert not res.ok and "was corrupt" in res.reason
    # The marker was saved, so the cap holds even though the file is valid JSON now.
    st = json.loads((d / "state.json").read_text())
    assert st[hl.STATE_CORRUPT_KEY] == {"at": T0, "problem": "corrupt JSON"}
    sandbox[0] = T0 + 3599
    assert not hl.reserve_refused_probes("platform.example").ok
    sandbox[0] = T0 + 3600
    assert hl.reserve_refused_probes("platform.example").ok


def test_corrupt_marker_written_by_a_normal_probe_still_caps(sandbox):
    # A live-check probe that runs before the refused check rewrites a corrupt state.json; the
    # marker it carries keeps the refused probes capped.
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    (d / "state.json").write_text("{corrupt")
    assert hl.run_probe("platform.example", answer(200, {}))[0] == 200
    assert json.loads((d / "state.json").read_text())[hl.STATE_CORRUPT_KEY]["at"] == T0
    sandbox[0] = T0 + 30
    assert not hl.reserve_refused_probes("platform.example").ok


@pytest.mark.parametrize("bad", ["x", None, {"at": "x"}, {"at": T0 + 3601}, {"at": -1}])
def test_bad_corrupt_marker_is_capped_and_reset(sandbox, bad):
    hl._save({hl.STATE_CORRUPT_KEY: bad})
    assert hl.refused_probes_check("platform.example")[0] is True
    assert not hl.reserve_refused_probes("platform.example").ok
    assert hl._load()[hl.STATE_CORRUPT_KEY]["at"] == T0


def test_unreadable_state_caps_refused_probes(sandbox):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    (d / "state.json").symlink_to(d / "elsewhere.json")
    capped, reason = hl.refused_probes_check("platform.example")
    assert capped and "fail closed" in reason
    res = hl.reserve_refused_probes("platform.example")
    assert not res.ok and "fail closed" in res.reason
    assert (d / "state.json").is_symlink() and not (d / "elsewhere.json").exists()


def test_reserve_fails_closed_when_the_save_fails(sandbox, monkeypatch):
    def boom(st):
        raise OSError(errno.EIO, "disk")
    monkeypatch.setattr(hl, "_save", boom)
    res = hl.reserve_refused_probes("platform.example")
    assert not res.ok and "fail closed" in res.reason


def test_reserve_fails_closed_when_the_lock_is_busy(sandbox):
    import fcntl
    d = os.environ["HOST_LOCK_DIR"]
    os.makedirs(d)
    with open(os.path.join(d, "lock"), "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        res = hl.reserve_refused_probes("platform.example", wait=0.1)
    assert not res.ok and "busy" in res.reason
    assert hl.refused_probes_last("platform.example") == 0.0


def test_reserve_checks_and_records_under_one_lock_hold(sandbox, monkeypatch):
    # The load, the decision and the save all happen inside one _locked() block.
    events = []
    real_locked, real_load, real_save = hl._locked, hl._load, hl._save
    depth = [0]

    import contextlib as _cl

    @_cl.contextmanager
    def spy_locked(wait=None):
        with real_locked(wait):
            depth[0] += 1
            events.append("lock")
            try:
                yield
            finally:
                depth[0] -= 1
                events.append("unlock")

    monkeypatch.setattr(hl, "_locked", spy_locked)
    monkeypatch.setattr(hl, "_load", lambda: events.append(("load", depth[0])) or real_load())
    monkeypatch.setattr(hl, "_save", lambda st: events.append(("save", depth[0])) or real_save(st))
    assert hl.reserve_refused_probes("platform.example").ok
    assert events == ["lock", ("load", 1), ("save", 1), "unlock"]


def test_two_racing_reservations_only_one_wins(sandbox):
    # Each reservation is check-plus-record under the flock, so two callers cannot both pass.
    results = []
    barrier = threading.Barrier(2)

    def go():
        barrier.wait()
        results.append(hl.reserve_refused_probes("platform.example", wait=5).ok)
    ths = [threading.Thread(target=go) for _ in range(2)]
    for th in ths:
        th.start()
    for th in ths:
        th.join(10)
    assert sorted(results) == [False, True]


def test_recording_one_host_keeps_other_hosts(sandbox):
    # Mutant R21: recording refused_probes_last for one host must not drop the others.
    assert hl.reserve_refused_probes("a.example").ok
    sandbox[0] = T0 + 10
    assert hl.reserve_refused_probes("b.example").ok
    last = hl._load()[hl.REFUSED_PROBES_LAST_KEY]
    assert last == {"a.example": T0, "b.example": T0 + 10}
    assert hl.refused_probes_check("a.example")[0] is True
    assert not hl.reserve_refused_probes("a.example").ok
    # A repair of one host's bad value keeps the others too.
    st = hl._load()
    st[hl.REFUSED_PROBES_LAST_KEY]["c.example"] = "bad"
    hl._save(st)
    assert not hl.reserve_refused_probes("c.example").ok
    assert hl._load()[hl.REFUSED_PROBES_LAST_KEY] == {"a.example": T0, "b.example": T0 + 10, "c.example": T0 + 10}


def test_release_restores_only_its_own_reservation(sandbox):
    hl._save({hl.REFUSED_PROBES_LAST_KEY: {"platform.example": T0 - 7200, "other.example": T0 - 5}})
    res = hl.reserve_refused_probes("platform.example")
    assert res.ok and res.prev == T0 - 7200
    hl.release_refused_probes(res)
    assert hl._load()[hl.REFUSED_PROBES_LAST_KEY] == {"platform.example": T0 - 7200, "other.example": T0 - 5}
    fresh = hl.reserve_refused_probes("new.example")
    hl.release_refused_probes(fresh)
    assert "new.example" not in hl._load()[hl.REFUSED_PROBES_LAST_KEY]
    # A newer value (another caller's send) is left alone.
    res = hl.reserve_refused_probes("platform.example")
    st = hl._load()
    st[hl.REFUSED_PROBES_LAST_KEY]["platform.example"] = T0 + 1
    hl._save(st)
    hl.release_refused_probes(res)
    assert hl._load()[hl.REFUSED_PROBES_LAST_KEY]["platform.example"] == T0 + 1
    hl.release_refused_probes(hl.Reservation(False, "capped"))  # a failed reservation is a no-op


# ---- Medium on 1f2976d: out-of-range refused-probes times never reach clock_text ----

FAR_BAD = ["1e12", "1e308", "Infinity", "-Infinity", "NaN", "-5", "-1e308"]


@pytest.mark.parametrize("text", FAR_BAD)
def test_out_of_range_refused_time_is_capped_and_rewritten_not_a_crash(sandbox, text):
    # 1e12 made clock_text raise ValueError and 1e308 OverflowError, crashing every run.
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    (d / "state.json").write_text('{"%s": {"platform.example": %s, "other.example": %r}}'
                                  % (hl.REFUSED_PROBES_LAST_KEY, text, T0 - 10))
    capped, reason = hl.refused_probes_check("platform.example")
    assert capped and "corrupt" in reason and "invalid time" not in reason
    res = hl.reserve_refused_probes("platform.example")
    assert not res.ok and "corrupt" in res.reason and "rewritten to now" in res.reason
    assert hl._load()[hl.REFUSED_PROBES_LAST_KEY] == {"platform.example": T0, "other.example": T0 - 10}
    sandbox[0] = T0 + 3600
    assert hl.reserve_refused_probes("platform.example").ok  # repaired value expires like a send


@pytest.mark.parametrize("text", ["1e12", "1e308", "Infinity", "NaN", "-5"])
def test_out_of_range_corrupt_marker_is_reset_not_a_crash(sandbox, text):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    (d / "state.json").write_text('{"%s": {"at": %s, "problem": "x"}}' % (hl.STATE_CORRUPT_KEY, text))
    assert hl.refused_probes_check("platform.example")[0] is True
    assert not hl.reserve_refused_probes("platform.example").ok
    assert hl._load()[hl.STATE_CORRUPT_KEY]["at"] == T0


@pytest.mark.parametrize("ts", [1e12, 1e308, float("inf"), float("nan"), -1e308, "x", None])
def test_clock_text_never_raises(ts):
    assert hl.clock_text(ts) == "invalid time"


def test_clock_text_still_formats_a_normal_time():
    assert hl.clock_text(T0) != "invalid time" and ":" in hl.clock_text(T0)


def test_reserve_fails_closed_on_value_or_overflow_errors(sandbox, monkeypatch):
    for exc in (ValueError("year is out of range"), OverflowError("too big")):
        def boom(*a, exc=exc):
            raise exc
        monkeypatch.setattr(hl, "_refused_decision", boom)
        res = hl.reserve_refused_probes("platform.example")
        assert not res.ok and "fail closed" in res.reason


# ---- L1 and L3 on 1f2976d: release retries, then records a pending release ----

def _hold_lock():
    import fcntl
    d = os.environ["HOST_LOCK_DIR"]
    os.makedirs(d, exist_ok=True)
    fh = open(os.path.join(d, "lock"), "a")
    fcntl.flock(fh, fcntl.LOCK_EX)
    return fh


def test_release_retries_before_giving_up(sandbox, monkeypatch):
    res = hl.reserve_refused_probes("platform.example")
    real_locked, calls = hl._locked, []

    def flaky(wait=None):
        calls.append(wait)
        if len(calls) < 3:
            raise hl.LockBusy("host lock busy")
        return real_locked(wait)
    monkeypatch.setattr(hl, "_locked", flaky)
    assert hl.release_refused_probes(res, wait=0.01) is True
    assert len(calls) == 3
    assert "platform.example" not in hl._load()[hl.REFUSED_PROBES_LAST_KEY]
    assert not (Path(os.environ["HOST_LOCK_DIR"]) / hl.RELEASE_PENDING_NAME).exists()


def test_release_with_lock_busy_records_pending_and_next_run_undoes_it(sandbox, capsys):
    hl._save({hl.REFUSED_PROBES_LAST_KEY: {"other.example": T0 - 5}})
    res = hl.reserve_refused_probes("platform.example")
    assert res.ok
    fh = _hold_lock()
    try:
        assert hl.release_refused_probes(res, wait=0.05) is True
    finally:
        fh.close()
    err = capsys.readouterr().err
    assert "reservation not released (LockBusy" in err and "recorded as pending" in err
    d = Path(os.environ["HOST_LOCK_DIR"])
    pend = d / hl.RELEASE_PENDING_NAME
    assert json.loads(pend.read_text()) == {"platform.example": {"at": T0, "prev": None}}
    assert oct(pend.stat().st_mode & 0o777) == "0o600"
    # The reservation is still in state.json, but nobody reports it as a send.
    assert hl._load()[hl.REFUSED_PROBES_LAST_KEY]["platform.example"] == T0
    sandbox[0] = T0 + 60
    capped, reason = hl.refused_probes_check("platform.example")
    assert not capped and "last sent" not in reason
    res2 = hl.reserve_refused_probes("platform.example")
    assert res2.ok, res2.reason  # the unreleased reservation was undone under the lock
    assert "undid refused-probes reservation not released last run: platform.example" in capsys.readouterr().err
    assert not pend.exists()
    assert hl._load()[hl.REFUSED_PROBES_LAST_KEY] == {"other.example": T0 - 5, "platform.example": T0 + 60}


def test_pending_release_with_a_real_prev_still_caps_on_that_send(sandbox):
    hl._save({hl.REFUSED_PROBES_LAST_KEY: {"platform.example": T0 - 3700}})
    res = hl.reserve_refused_probes("platform.example")
    hl._note_release_pending(res)
    sandbox[0] = T0 + 10
    assert hl.reserve_refused_probes("platform.example").ok  # prev was 3710 s ago: free
    # A pending entry whose time no longer matches (a real send since) is dropped, not applied.
    hl._note_release_pending(hl.Reservation(True, at=T0 - 1, prev=None, host="platform.example"))
    sandbox[0] = T0 + 20
    res3 = hl.reserve_refused_probes("platform.example")
    assert not res3.ok and "last sent at" in res3.reason
    assert not (Path(os.environ["HOST_LOCK_DIR"]) / hl.RELEASE_PENDING_NAME).exists()


def test_release_save_failure_records_pending(sandbox, monkeypatch, capsys):
    # Reviewer's V34 survivor: the except branch of release_refused_probes was never run.
    res = hl.reserve_refused_probes("platform.example")

    def boom(st):
        raise OSError(errno.EIO, "disk")
    real_save = hl._save
    monkeypatch.setattr(hl, "_save", boom)
    assert hl.release_refused_probes(res, wait=0.01) is True
    assert "reservation not released (OSError" in capsys.readouterr().err
    monkeypatch.setattr(hl, "_save", real_save)
    pend = Path(os.environ["HOST_LOCK_DIR"]) / hl.RELEASE_PENDING_NAME
    assert json.loads(pend.read_text())["platform.example"]["at"] == T0
    assert hl.reserve_refused_probes("platform.example").ok


def test_release_failure_with_no_pending_write_keeps_reservation_and_says_so(sandbox, monkeypatch, capsys):
    res = hl.reserve_refused_probes("platform.example")
    monkeypatch.setattr(hl, "_locked", lambda wait=None: (_ for _ in ()).throw(hl.LockBusy("host lock busy")))

    def no_write(r):
        raise OSError(errno.EROFS, "read only")
    monkeypatch.setattr(hl, "_note_release_pending", no_write)
    assert hl.release_refused_probes(res, wait=0.01) is False
    err = capsys.readouterr().err
    assert "reservation kept (OSError" in err
    assert "recorded as pending" not in err and "the next run undoes it" not in err
    assert hl._load()[hl.REFUSED_PROBES_LAST_KEY]["platform.example"] == T0  # fail closed


@pytest.mark.parametrize("kind", ["symlink", "fifo", "badjson", "list"])
def test_unusable_pending_file_is_ignored_and_reservation_stays(sandbox, kind):
    res = hl.reserve_refused_probes("platform.example")
    assert res.ok
    d = Path(os.environ["HOST_LOCK_DIR"])
    pend = d / hl.RELEASE_PENDING_NAME
    target = d / "elsewhere.json"
    target.write_text(json.dumps({"platform.example": {"at": T0, "prev": None}}))
    if kind == "symlink":
        pend.symlink_to(target)
    elif kind == "fifo":
        os.mkfifo(pend)
    elif kind == "badjson":
        pend.write_text("{bad")
    else:
        pend.write_text("[1]")
    sandbox[0] = T0 + 60
    res2 = run_quickly(lambda: hl.reserve_refused_probes("platform.example"))
    assert not res2.ok and "last sent at" in res2.reason  # nothing undone: fail closed


def test_pending_symlink_swapped_in_after_lstat_is_not_followed(sandbox, monkeypatch):
    # The lstat check passes, then the pending file is a symlink by the open: O_NOFOLLOW must
    # refuse it, so a planted target cannot undo a reservation.
    res = hl.reserve_refused_probes("platform.example")
    d = Path(os.environ["HOST_LOCK_DIR"])
    target = d / "planted.json"
    target.write_text(json.dumps({"platform.example": {"at": T0, "prev": None}}))
    (d / hl.RELEASE_PENDING_NAME).symlink_to(target)
    real_stat = hl.os.stat

    def regular_stat(p, *a, **k):
        r = real_stat(p, *a, **k)
        if p == hl.RELEASE_PENDING_NAME:
            return os.stat_result((stat.S_IFREG | 0o600,) + tuple(r)[1:])
        return r
    monkeypatch.setattr(hl.os, "stat", regular_stat)
    sandbox[0] = T0 + 60
    res2 = hl.reserve_refused_probes("platform.example")
    assert res.ok and not res2.ok and "last sent at" in res2.reason


def test_non_regular_pending_file_is_refused_at_lstat_not_opened(sandbox, monkeypatch):
    hl.reserve_refused_probes("platform.example")
    d = Path(os.environ["HOST_LOCK_DIR"])
    os.mkfifo(d / hl.RELEASE_PENDING_NAME)
    opened, real_open = [], hl.os.open

    def spy_open(p, *a, **k):
        opened.append(p)
        return real_open(p, *a, **k)
    monkeypatch.setattr(hl.os, "open", spy_open)
    sandbox[0] = T0 + 60
    assert not run_quickly(lambda: hl.reserve_refused_probes("platform.example")).ok
    assert hl.RELEASE_PENDING_NAME not in opened


@pytest.mark.parametrize("v,ok", [(T0, True), (1, True), (float("inf"), False), (float("-inf"), False),
                                  (float("nan"), False), (0, False), (-1, False), (True, False), ("1", False)])
def test_finite_epoch_contract(v, ok):
    assert hl._finite_epoch(v) is ok


# ---- L4 on 1f2976d: an unusable state.json names the operator section ----

@pytest.mark.parametrize("kind", ["symlink", "fifo"])
def test_unusable_state_reason_names_the_doc_section(sandbox, kind):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    if kind == "symlink":
        (d / "state.json").symlink_to(d / "elsewhere.json")
    else:
        os.mkfifo(d / "state.json")
    res = run_quickly(lambda: hl.reserve_refused_probes("platform.example"))
    assert not res.ok and hl.STATE_HELP in res.reason
    assert "Clearing an unusable host-lock state" in hl.STATE_HELP
    doc = (SCRIPTS.parent / "docs" / "deploy-dreamhost.md").read_text()
    assert "#### Clearing an unusable host-lock state\n" in doc
    sec = doc.split("#### Clearing an unusable host-lock state\n", 1)[1].split("\n#### ", 1)[0]
    assert "Move it aside, do not delete it" in sec and "Never remove or move `lock`" in sec


def test_corrupt_json_state_clears_by_itself_after_the_cap(sandbox):
    # The timed exit for a corrupt (regular file) state.json: repeated runs inside the hour do
    # not extend the cap; 60 minutes after the first one refused probes are allowed again.
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    (d / "state.json").write_text("{corrupt")
    for k in range(6):
        sandbox[0] = T0 + k * 600
        assert not hl.reserve_refused_probes("platform.example").ok
    sandbox[0] = T0 + 3600
    assert hl.reserve_refused_probes("platform.example").ok


def test_moving_state_aside_per_the_doc_clears_it(sandbox):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    os.mkfifo(d / "state.json")
    assert not run_quickly(lambda: hl.reserve_refused_probes("platform.example")).ok
    (d / "state.json").rename(d / "state.json.bad-20261127-1200")
    assert (d / "lock").exists()
    assert hl.main(["status"]) == 0
    assert hl.reserve_refused_probes("platform.example").ok


# ---- state dir opened O_DIRECTORY | O_NOFOLLOW; writes through dir_fd (Lows 2 and 3 on 747b289) ----

def _swap_dir_for_symlink(d, target):
    """Replace the state dir d with a symlink to target (the dir is moved aside, not deleted)."""
    aside = d.parent / (d.name + ".aside")
    d.rename(aside)
    d.symlink_to(target)
    return aside


def test_state_dir_symlink_after_lstat_is_not_chmodd_or_written(monkeypatch):
    # The lstat passes (a real dir), then the dir is swapped for a symlink before the open:
    # O_DIRECTORY | O_NOFOLLOW refuses it, so nothing is chmod'd or written through it.
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    target = d.parent / "outside"
    target.mkdir(mode=0o755)
    real_lstat = hl._state_dir_lstat
    swapped = []

    def lstat_then_swap():
        st = real_lstat()
        if st is not None and not swapped:
            swapped.append(_swap_dir_for_symlink(d, target))
        return st
    monkeypatch.setattr(hl, "_state_dir_lstat", lstat_then_swap)
    with pytest.raises(hl.NotRegularFile):
        hl._save({"ok": 1})
    assert oct(target.stat().st_mode & 0o777) == oct(0o755)
    assert list(target.iterdir()) == []


def test_ensure_dir_tightens_with_fchmod_not_a_path_chmod(monkeypatch):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o755)
    d.chmod(0o755)
    calls = []
    real_chmod = os.chmod
    monkeypatch.setattr(hl.os, "chmod", lambda *a, **k: calls.append(a) or real_chmod(*a, **k))
    hl._ensure_dir()
    assert calls == []  # no path chmod at all
    assert oct(d.stat().st_mode & 0o777) == oct(0o700)


def test_save_writes_through_dir_fd_even_if_the_dir_is_swapped_after_open(monkeypatch):
    # The dir is swapped for a symlink AFTER the O_NOFOLLOW open: the unlink, the tmp create and
    # the rename all use dir_fd, so state.json lands in the dir that was checked, never outside.
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    target = d.parent / "outside"
    target.mkdir(mode=0o755)
    real_fd = hl._ensure_dir_fd
    aside = []

    def fd_then_swap():
        fd = real_fd()
        aside.append(_swap_dir_for_symlink(d, target))
        return fd
    monkeypatch.setattr(hl, "_ensure_dir_fd", fd_then_swap)
    hl._save({"ok": 1})
    assert list(target.iterdir()) == []
    assert json.loads((aside[0] / "state.json").read_text()) == {"ok": 1}
    assert not (aside[0] / "state.json.tmp").exists()


def test_load_reads_through_dir_fd_even_if_the_dir_is_swapped_after_open(monkeypatch):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    (d / "state.json").write_text(json.dumps({"quiet_reason": "checked-dir"}))
    target = d.parent / "outside"
    target.mkdir(mode=0o755)
    (target / "state.json").write_text(json.dumps({"quiet_reason": "outside"}))
    real_open_dir = hl._open_dir_fd

    def open_then_swap(path):
        fd = real_open_dir(path)
        _swap_dir_for_symlink(d, target)
        return fd
    monkeypatch.setattr(hl, "_open_dir_fd", open_then_swap)
    assert hl._load()["quiet_reason"] == "checked-dir"


# ---- repair guards (Low 4 on 747b289): each test fails when that guard alone is removed ----

def _fake_owned_0400(monkeypatch, name, uid=None):
    real = hl._lstat_regular

    def fake_lstat(path):
        if Path(path).name == name:
            class Fake:
                st_mode = stat.S_IFREG | 0o400
                st_uid = os.geteuid() if uid is None else uid
            return Fake()
        return real(path)
    monkeypatch.setattr(hl, "_lstat_regular", fake_lstat)


def test_repair_s_isreg_guard_refuses_a_fifo_swapped_in_after_lstat(monkeypatch):
    # lstat said "regular file we own, 0400"; by the O_PATH open it is a FIFO. The fstat S_ISREG
    # guard refuses it: no chmod, no probe. Without that guard the FIFO is chmod'd to 0600.
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    fifo = d / "lock"
    os.mkfifo(fifo, 0o400)
    os.chmod(fifo, 0o400)
    _fake_owned_0400(monkeypatch, "lock")
    sent = []
    with pytest.raises(hl.HostLockIOError) as e:
        run_quickly(lambda: hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, "")))
    assert isinstance(e.value.__cause__, hl.NotRegularFile)
    assert sent == []
    assert stat.S_ISFIFO(os.lstat(fifo).st_mode)
    assert oct(os.lstat(fifo).st_mode & 0o777) == oct(0o400)


def test_repair_uid_guard_refuses_a_file_owned_by_someone_else_at_open(monkeypatch):
    # lstat said "ours"; the fstat of the opened inode says another uid owns it (a swap after the
    # lstat). The uid guard refuses it: no chmod. geteuid is faked so the real file (ours) reads as
    # someone else's at fstat time. Without that guard the file is chmod'd to 0600.
    other = os.geteuid() + 4242
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    lock = d / "lock"
    lock.write_text("")
    lock.chmod(0o400)
    _fake_owned_0400(monkeypatch, "lock", uid=other)
    monkeypatch.setattr(hl.os, "geteuid", lambda: other)
    sent = []
    with pytest.raises(hl.HostLockIOError) as e:
        hl.run_probe("platform.sourflour.org", lambda: sent.append(1) or (200, {}, ""))
    assert isinstance(e.value.__cause__, hl.NotRegularFile)
    assert sent == []
    assert oct(lock.stat().st_mode & 0o777) == oct(0o400)


# ---- L2 on 1f2976d: a spawned host_lock.py writes only under tmp ----

def _real_snapshot():
    """(name, size, mtime_ns) of every file in the real host-lock and health dirs, read only."""
    out = []
    for sub in ("host-lock", "health"):
        d = os.path.join("/workspace/hello-db-status", sub)
        if os.path.isdir(d):
            for n in sorted(os.listdir(d)):
                st_ = os.lstat(os.path.join(d, n))
                out.append((sub, n, st_.st_size, st_.st_mtime_ns))
    return out


def test_spawned_host_lock_py_writes_only_under_tmp(tmp_path):
    iso = os.environ["HOST_LOCK_DIR"]
    base = str(tmp_path.parent) + os.sep  # the pytest basetemp; conftest's iso dir sits beside tmp_path
    assert iso.startswith(base) and os.environ["STATUS_DIR"].startswith(base)
    assert hl.DEFAULT_DIR.startswith(base) and iso.startswith(os.environ["STATUS_DIR"])
    b = tmp_path / "bin"
    b.mkdir()
    (b / "curl").write_text(FAKE_CURL)
    (b / "curl").chmod(0o755)
    log = tmp_path / "curl.log"
    before = _real_snapshot()
    env = child_env(HOST_CURL_BIN=str(b / "curl"), FAKE_CURL_LOG=str(log), HOST_LOCK_MIN_GAP_S="0",
                    FAKE_CURL_HEADERS="HTTP/1.1 429 Too Many Requests|Retry-After: 60|copper-block-reason: X")
    p = subprocess.run([sys.executable, str(SCRIPTS / "host_lock.py"), "curl", "-sS", "http://127.0.0.1:9/x"],
                       capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 0, p.stderr
    assert log.read_text().count("http://127.0.0.1:9/x") == 1
    st = json.loads((Path(iso) / "state.json").read_text())
    assert st["last_host_block"]["host"] == "127.0.0.1"
    assert (Path(iso) / "callers.jsonl").exists()
    status = Path(os.environ["STATUS_DIR"])
    written = sorted(str(q.relative_to(status)) for q in status.rglob("*") if q.is_file())
    assert written and all(w.startswith("host-lock/") for w in written), written
    assert _real_snapshot() == before  # the real host-lock and health dirs are untouched


def test_child_env_refuses_the_real_dirs(monkeypatch):
    monkeypatch.setenv("HOST_LOCK_DIR", "/workspace/hello-db-status/host-lock")
    with pytest.raises(AssertionError, match="HOST_LOCK_DIR"):
        child_env()
    monkeypatch.setenv("HOST_LOCK_DIR", "/tmp/x")
    monkeypatch.setenv("STATUS_DIR", "/workspace/hello-db-status")
    with pytest.raises(AssertionError, match="STATUS_DIR"):
        child_env()
    monkeypatch.delenv("STATUS_DIR")
    with pytest.raises(AssertionError, match="STATUS_DIR"):
        child_env()


# ---- L1 on 2de1f08: a huge int in any state number is corrupt, never an OverflowError ----

BIG = 10 ** 400  # float(BIG) and math.isfinite(BIG) raise OverflowError


@pytest.mark.parametrize("v,ok", [(T0, True), (1, True), (10 ** 400, False), (-10 ** 400, False),
                                  (10 ** 308, False), (10 ** 300, False), (1e300, False), (1e301, False),
                                  (10 ** 299, True), (float("inf"), False), (float("nan"), False)])
def test_plausible_num_contract(v, ok):
    assert (hl._plausible_num(v) is not None) is ok
    assert hl._num(v) == (float(v) if ok else 0.0)  # _num never raises


@pytest.mark.parametrize("v", [BIG, -BIG, 10 ** 308, 1e301])
def test_finite_epoch_rejects_ints_too_big_for_a_float(v):
    assert hl._finite_epoch(v) is False


def _write_state(obj):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700, exist_ok=True)
    (d / "state.json").write_text(json.dumps(obj))  # a 400 digit int is valid JSON


@pytest.mark.parametrize("big", [BIG, -BIG, 10 ** 308])
def test_huge_refused_time_is_corrupt_capped_and_rewritten(sandbox, big):
    _write_state({hl.REFUSED_PROBES_LAST_KEY: {"platform.example": big, "other.example": T0 - 10}})
    capped, reason = hl.refused_probes_check("platform.example")  # used to raise OverflowError
    assert capped and "corrupt" in reason
    res = hl.reserve_refused_probes("platform.example")
    assert not res.ok and "corrupt" in res.reason and "rewritten to now" in res.reason
    assert hl._load()[hl.REFUSED_PROBES_LAST_KEY] == {"platform.example": T0, "other.example": T0 - 10}
    sandbox[0] = T0 + 3600
    assert hl.reserve_refused_probes("platform.example").ok  # the timed exit: needs no operator


@pytest.mark.parametrize("big", [BIG, -BIG, 10 ** 308])
def test_huge_corrupt_marker_time_is_reset_on_reserve_and_capped_on_check(sandbox, big):
    _write_state({hl.STATE_CORRUPT_KEY: {"at": big, "problem": "x"}})
    capped, reason = hl.refused_probes_check("platform.example")
    assert capped and "marker is corrupt" in reason
    res = hl.reserve_refused_probes("platform.example")
    assert not res.ok and "marker is corrupt" in res.reason
    assert hl._load()[hl.STATE_CORRUPT_KEY]["at"] == T0  # rewritten, so the cap clears 60 minutes later
    sandbox[0] = T0 + 3601
    assert hl.reserve_refused_probes("platform.example").ok


@pytest.mark.parametrize("keys", [("quiet_until",), ("quiet_set_at",), ("quiet_until", "quiet_set_at")])
@pytest.mark.parametrize("path", ["reserve", "check", "probe", "quiet_until", "status"])
def test_huge_quiet_field_is_dropped_as_corrupt_on_every_path(sandbox, capsys, keys, path):
    st = {"quiet_until": T0 + 100, "quiet_set_at": T0, "quiet_reason": "x"}
    st.update({k: BIG for k in keys})
    _write_state(st)
    if path == "reserve":
        assert hl.reserve_refused_probes("platform.example").ok
    elif path == "check":
        assert hl.refused_probes_check("platform.example") == (False, "")
    elif path == "probe":
        sent = []
        assert hl.run_probe("platform.example", lambda: sent.append(1) or (200, {}, ""))[0] == 200
        assert sent == [1]  # no window and no crash: a corrupt window never blocks
    elif path == "quiet_until":
        assert hl.quiet_until() == 0.0 and hl.quiet_message() == ""
    else:
        assert hl.main(["status"]) == 0
        assert "no quiet window open" in capsys.readouterr().out
    on_disk = json.loads((Path(os.environ["HOST_LOCK_DIR"]) / "state.json").read_text())
    assert "quiet_until" not in on_disk and "quiet_set_at" not in on_disk  # rewritten like the other corrupt cases
    assert on_disk["corrupt_quiet_dropped"]["quiet_reason"] == "x"
    assert "dropped quiet window; " in capsys.readouterr().err or path == "status"


def test_huge_quiet_field_message_names_the_field(sandbox, capsys):
    _write_state({"quiet_until": BIG, "quiet_set_at": T0})
    hl._load()
    assert "dropped quiet window; quiet_until is not a usable number" in capsys.readouterr().err


@pytest.mark.parametrize("bad", [BIG, float("nan"), float("inf"), "x", None, True, 1e301, [1]])
def test_unusable_quiet_value_is_dropped_but_a_real_window_is_kept(sandbox, bad):
    _write_state({"quiet_until": bad, "quiet_set_at": T0})
    assert hl.quiet_until() == 0.0
    assert "quiet_until" not in json.loads((Path(os.environ["HOST_LOCK_DIR"]) / "state.json").read_text())
    _write_state({"quiet_until": T0 + 100, "quiet_set_at": T0})
    assert hl.quiet_until() == T0 + 100  # a normal window is untouched


@pytest.mark.parametrize("field", ["longest_retry_after_s", "last_probe_end"])
def test_huge_other_numeric_field_never_crashes_and_is_rewritten(sandbox, field):
    _write_state({field: BIG})
    assert hl.main(["status"]) == 0
    assert hl.reserve_refused_probes("platform.example").ok
    assert hl.refused_probes_check("other.example") == (False, "")
    hl.run_probe("platform.example", answer(429, BLOCK))
    st = hl._load()
    assert st["last_probe_end"] == T0
    assert st["longest_retry_after_s"] == 300.0  # the 429 just rewrote it from 0, not from a huge int


@pytest.mark.parametrize("key", ["last_host_block", "last_app_429"])
def test_huge_time_in_a_last_429_entry_is_shown_as_invalid_not_a_crash(sandbox, capsys, key):
    _write_state({key: {"at": BIG, "host": "platform.example"}})
    assert hl.main(["status"]) == 0
    assert f"{key}: platform.example at " in capsys.readouterr().out


def test_huge_prev_in_a_pending_entry_is_corrupt_not_a_crash(sandbox):
    _write_state({hl.REFUSED_PROBES_LAST_KEY: {"platform.example": T0}})
    d = Path(os.environ["HOST_LOCK_DIR"])
    (d / hl.RELEASE_PENDING_NAME).write_text(json.dumps({"platform.example": {"at": T0, "prev": BIG}}))
    capped, reason = hl.refused_probes_check("platform.example")
    assert capped and "corrupt" in reason
    sandbox[0] = T0 + 60
    res = hl.reserve_refused_probes("platform.example")
    assert not res.ok and "rewritten to now" in res.reason
    assert hl._load()[hl.REFUSED_PROBES_LAST_KEY]["platform.example"] == T0 + 60


@pytest.mark.parametrize("field", ["quiet_until", "quiet_set_at"])
def test_host_curl_sh_with_a_huge_quiet_field_does_not_traceback(fake_curl, field):
    # Loopback URL and a fake curl on PATH: nothing leaves the box. host_curl.sh used to die with
    # an OverflowError traceback (exit 1) on a huge quiet_until.
    _write_state({"quiet_until": BIG, "quiet_set_at": time.time() if field == "quiet_until" else BIG})
    p, calls = fake_curl("HTTP/1.1 200 OK", "-sS", "-o", "/dev/null", "http://127.0.0.1:9/x")
    assert "Traceback" not in p.stderr and "OverflowError" not in p.stderr, p.stderr
    assert p.returncode == 0, p.stderr
    assert len(calls) == 1  # the corrupt window did not block the probe, and nothing crashed
    assert "dropped quiet window; " in p.stderr
    on_disk = json.loads((Path(os.environ["HOST_LOCK_DIR"]) / "state.json").read_text())
    assert "quiet_until" not in on_disk and "quiet_set_at" not in on_disk


def test_host_lock_status_cli_with_huge_fields_does_not_traceback():
    _write_state({"quiet_until": BIG, "quiet_set_at": BIG, "longest_retry_after_s": BIG,
                  "last_host_block": {"at": BIG, "host": "h"}})
    p = subprocess.run([sys.executable, str(SCRIPTS / "host_lock.py"), "status"], capture_output=True,
                       text=True, env=child_env(), timeout=60)
    assert p.returncode == 0 and "Traceback" not in p.stderr, p.stderr
    assert "no quiet window open" in p.stdout


# ---- L2 on 2de1f08: a directory at the pending name; concurrent failed releases ----

def _unusable_pending_text(s):
    return "unusable pending path" in s and "Clearing an unusable host-lock state" in s


def test_directory_at_pending_name_fails_closed_without_a_false_last_sent(sandbox, capsys):
    res = hl.reserve_refused_probes("platform.example")
    assert res.ok
    d = Path(os.environ["HOST_LOCK_DIR"])
    (d / hl.RELEASE_PENDING_NAME).mkdir()
    fh = _hold_lock()  # every release try finds the lock busy, so it needs the pending file
    try:
        assert hl.release_refused_probes(res, wait=0.01) is False  # reservation kept
    finally:
        fh.close()
    err = capsys.readouterr().err
    assert "reservation kept (PendingPathUnusable" in err and _unusable_pending_text(err)
    assert (d / hl.RELEASE_PENDING_NAME).is_dir()  # left alone
    sandbox[0] = T0 + 60
    capped, reason = hl.refused_probes_check("platform.example")
    assert capped and _unusable_pending_text(reason) and "last sent" not in reason
    res2 = hl.reserve_refused_probes("platform.example")
    assert not res2.ok and _unusable_pending_text(res2.reason) and "last sent" not in res2.reason


def test_directory_at_pending_name_blocks_a_fresh_host_too(sandbox):
    (Path(os.environ["HOST_LOCK_DIR"]) / hl.RELEASE_PENDING_NAME).mkdir(parents=True)
    res = hl.reserve_refused_probes("platform.example")
    assert not res.ok and _unusable_pending_text(res.reason) and "fail closed" in res.reason
    assert "platform.example" not in (hl._load().get(hl.REFUSED_PROBES_LAST_KEY) or {})  # nothing recorded


def test_directory_at_pending_name_cleared_per_the_doc_lets_probes_go_after_the_cap(sandbox):
    res = hl.reserve_refused_probes("platform.example")
    d = Path(os.environ["HOST_LOCK_DIR"])
    (d / hl.RELEASE_PENDING_NAME).mkdir()
    sandbox[0] = T0 + 10
    assert not hl.reserve_refused_probes("platform.example").ok
    (d / hl.RELEASE_PENDING_NAME).rename(d / (hl.RELEASE_PENDING_NAME + ".bad"))  # the doc: move it aside
    assert not hl.reserve_refused_probes("platform.example").ok  # still capped by the kept reservation
    sandbox[0] = T0 + 3601
    assert res.ok and hl.reserve_refused_probes("platform.example").ok


def test_release_still_works_with_a_directory_at_the_pending_name_when_the_lock_is_free(sandbox):
    res = hl.reserve_refused_probes("platform.example")
    (Path(os.environ["HOST_LOCK_DIR"]) / hl.RELEASE_PENDING_NAME).mkdir()
    assert hl.release_refused_probes(res, wait=0.5) is True  # released under the lock: no pending needed
    assert "platform.example" not in hl._load()[hl.REFUSED_PROBES_LAST_KEY]


def _slow_read_hook(monkeypatch, parties):
    """After the real pending read, wait (up to 0.5 s) for the other writer: with no lock both
    read the same map and the second rename drops the first entry; with the lock the second
    reader cannot start until the first has written, so the barrier simply times out."""
    barrier = threading.Barrier(parties)
    real = hl._read_release_pending

    def read(dfd):
        out = real(dfd)
        try:
            barrier.wait(timeout=0.5)
        except threading.BrokenBarrierError:
            pass
        return out
    monkeypatch.setattr(hl, "_read_release_pending", read)


def test_two_concurrent_failed_releases_both_land_threads(sandbox, monkeypatch):
    _slow_read_hook(monkeypatch, 2)
    errs = []

    def note(host):
        try:
            hl._note_release_pending(hl.Reservation(True, at=T0, prev=None, host=host))
        except BaseException as e:  # noqa: BLE001  surface any failure in the main thread
            errs.append(e)
    ths = [threading.Thread(target=note, args=(h,)) for h in ("a.example", "b.example")]
    for t in ths:
        t.start()
    for t in ths:
        t.join(20)
    assert not errs, errs
    got = json.loads((Path(os.environ["HOST_LOCK_DIR"]) / hl.RELEASE_PENDING_NAME).read_text())
    assert set(got) == {"a.example", "b.example"}


NOTE_MANY = r"""
import sys
sys.path.insert(0, sys.argv[1])
import host_lock
tag, n, go = sys.argv[2], int(sys.argv[3]), sys.argv[4]
import os, time
while not os.path.exists(go):
    time.sleep(0.001)
for i in range(n):
    host_lock._note_release_pending(host_lock.Reservation(True, at=1.0, prev=None, host=f"{tag}{i}.example"))
"""


def test_two_processes_noting_releases_at_once_lose_nothing(tmp_path):
    go = tmp_path / "go"
    procs = [subprocess.Popen([sys.executable, "-c", NOTE_MANY, str(SCRIPTS), tag, "60", str(go)],
                              env=child_env(), stderr=subprocess.PIPE, text=True) for tag in ("a", "b")]
    go.write_text("go")
    for p in procs:
        _, err = p.communicate(timeout=120)
        assert p.returncode == 0, err
    got = json.loads((Path(os.environ["HOST_LOCK_DIR"]) / hl.RELEASE_PENDING_NAME).read_text())
    assert len(got) == 120 and set(got) == {f"{t}{i}.example" for t in "ab" for i in range(60)}


def test_reserve_waits_for_a_writer_holding_the_pending_lock(sandbox):
    # A failed release adds an entry while reserve reads and then deletes the file: the entry must
    # not be deleted unapplied. reserve takes the same pending lock around read, apply and unlink.
    hl.reserve_refused_probes("platform.example")
    hl._note_release_pending(hl.Reservation(True, at=T0, prev=None, host="platform.example"))
    out, started = [], threading.Event()

    def reserve():
        started.set()
        out.append(hl.reserve_refused_probes("platform.example"))
    sandbox[0] = T0 + 60
    with hl._pending_locked():
        th = threading.Thread(target=reserve, daemon=True)
        th.start()
        started.wait(5)
        th.join(0.4)
        assert th.is_alive() and not out  # blocked on the pending lock, not racing it
    th.join(20)
    assert out and out[0].ok  # then applied the pending undo and reserved


def test_pending_lock_busy_skips_the_reserve_and_keeps_the_reservation_on_release(sandbox, monkeypatch, capsys):
    res = hl.reserve_refused_probes("platform.example")
    hl._note_release_pending(hl.Reservation(True, at=T0, prev=None, host="other.example"))
    monkeypatch.setattr(hl, "PENDING_LOCK_WAIT_S", 0.05)
    with hl._pending_locked():
        out = []
        th = threading.Thread(target=lambda: out.append(hl.reserve_refused_probes("platform.example")))
        th.start()
        th.join(2.5)  # the module wait is 0.05 s here; the default is 5 s, so this proves it is read at call time
        assert not th.is_alive() and out and not out[0].ok and "pending lock busy" in out[0].reason
        fh = _hold_lock()
        try:
            assert hl.release_refused_probes(res, wait=0.01) is False
        finally:
            fh.close()
    assert "reservation kept (LockBusy" in capsys.readouterr().err


# ---- L3 on 2de1f08: N19, N24, N15 ----

def test_n19_reserve_saves_the_undo_before_it_decides(sandbox, capsys):
    # platform.example holds an unsent reservation (pending), other.example a real send 10 s ago.
    hl._save({hl.REFUSED_PROBES_LAST_KEY: {"platform.example": T0, "other.example": T0 - 10}})
    (Path(os.environ["HOST_LOCK_DIR"]) / hl.RELEASE_PENDING_NAME).write_text(
        json.dumps({"platform.example": {"at": T0, "prev": None}}))
    res = hl.reserve_refused_probes("other.example")  # capped: this call itself saves nothing else
    assert not res.ok and "last sent at" in res.reason
    assert "undid refused-probes reservation not released last run: platform.example" in capsys.readouterr().err
    assert hl._load()[hl.REFUSED_PROBES_LAST_KEY] == {"other.example": T0 - 10}  # the undo reached state.json
    assert not (Path(os.environ["HOST_LOCK_DIR"]) / hl.RELEASE_PENDING_NAME).exists()
    assert hl.reserve_refused_probes("platform.example").ok  # and it is not reported as a send


def test_n19_failed_save_after_apply_keeps_the_pending_file(sandbox, monkeypatch):
    hl._save({hl.REFUSED_PROBES_LAST_KEY: {"platform.example": T0}})
    pend = Path(os.environ["HOST_LOCK_DIR"]) / hl.RELEASE_PENDING_NAME
    pend.write_text(json.dumps({"platform.example": {"at": T0, "prev": None}}))

    def boom(st):
        raise OSError(errno.EIO, "disk")
    monkeypatch.setattr(hl, "_save", boom)
    res = hl.reserve_refused_probes("platform.example")
    assert not res.ok and "fail closed" in res.reason
    assert pend.exists()  # the file goes only after the undo was saved


def test_n24_release_waits_up_to_its_wait_for_the_lock_on_each_try(sandbox, monkeypatch):
    res = hl.reserve_refused_probes("platform.example")
    real_locked, waits = hl._locked, []

    def spy(wait=None):
        waits.append(wait)
        raise hl.LockBusy("host lock busy")
    monkeypatch.setattr(hl, "_locked", spy)
    assert hl.release_refused_probes(res, wait=0.37, attempts=4) is True  # recorded as pending
    assert waits == [0.37] * 4
    waits.clear()
    hl.release_refused_probes(res)
    assert waits == [1.0] * 3  # the defaults: wait 1 s, 3 tries
    monkeypatch.setattr(hl, "_locked", real_locked)


def test_n24_release_really_waits_for_a_lock_that_frees_up(sandbox):
    res = hl.reserve_refused_probes("platform.example")
    fh = _hold_lock()
    threading.Timer(0.4, fh.close).start()  # closing the file drops its flock
    t0 = time.monotonic()
    assert hl.release_refused_probes(res, wait=5.0, attempts=1) is True
    assert 0.3 < time.monotonic() - t0 < 4.0
    assert not (Path(os.environ["HOST_LOCK_DIR"]) / hl.RELEASE_PENDING_NAME).exists()  # released, not pending
    assert "platform.example" not in hl._load()[hl.REFUSED_PROBES_LAST_KEY]


def test_n24_a_short_wait_gives_up_on_a_held_lock_quickly(sandbox):
    res = hl.reserve_refused_probes("platform.example")
    fh = _hold_lock()
    try:
        t0 = time.monotonic()
        assert hl.release_refused_probes(res, wait=0.05, attempts=2) is True
        assert time.monotonic() - t0 < 3.0
    finally:
        fh.close()
    assert (Path(os.environ["HOST_LOCK_DIR"]) / hl.RELEASE_PENDING_NAME).exists()  # fell back to pending


def test_n15_a_stale_pending_tmp_is_unlinked_not_a_failure(sandbox):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    tmp = d / f"{hl.RELEASE_PENDING_NAME}.{os.getpid()}.tmp"
    tmp.write_text("left over from a crashed run")
    hl._note_release_pending(hl.Reservation(True, at=T0, prev=None, host="platform.example"))
    assert json.loads((d / hl.RELEASE_PENDING_NAME).read_text()) == {"platform.example": {"at": T0, "prev": None}}
    assert not tmp.exists()  # renamed over the pending file, the old leftover is gone


def test_n15_a_stale_pending_tmp_symlink_is_removed_not_written_through(sandbox):
    d = Path(os.environ["HOST_LOCK_DIR"])
    d.mkdir(mode=0o700)
    target = d / "planted.txt"
    target.write_text("keep me")
    tmp = d / f"{hl.RELEASE_PENDING_NAME}.{os.getpid()}.tmp"
    tmp.symlink_to(target)
    hl._note_release_pending(hl.Reservation(True, at=T0, prev=None, host="platform.example"))
    assert target.read_text() == "keep me"
    assert not tmp.is_symlink() and not tmp.exists()
    assert "platform.example" in json.loads((d / hl.RELEASE_PENDING_NAME).read_text())


# ---- lows 6: the negative-float abs guard, the corrupt_quiet_dropped copy, a bad pending lock ----

@pytest.mark.parametrize("v", [-1e300, -1e301, -1e308, -(10 ** 301)], ids=["-1e300", "-1e301", "-1e308", "-10**301"])
def test_plausible_num_refuses_a_negative_number_past_the_limit(v):
    # NUM_LIMIT bounds the absolute value. Without abs() the check is `f < NUM_LIMIT`, which
    # every hugely negative finite float passes.
    assert hl._plausible_num(v) is None
    assert hl._num(v) == 0.0


@pytest.mark.parametrize("v", [-1e299, -5.0, -1, 0])
def test_plausible_num_keeps_a_negative_number_inside_the_limit(v):
    assert hl._plausible_num(v) == float(v)


@pytest.mark.parametrize("key", ["quiet_until", "quiet_set_at"])
def test_hugely_negative_quiet_field_is_dropped_as_corrupt(sandbox, capsys, key):
    st = {"quiet_until": T0 + 100, "quiet_set_at": T0, "quiet_reason": "x"}
    st[key] = -1e301  # a finite float, so only the abs guard in _plausible_num catches it
    _write_state(st)
    assert hl.quiet_until() == 0.0 and hl.quiet_message() == ""
    assert f"{key} is not a usable number" in capsys.readouterr().err
    assert hl._load()["corrupt_quiet_dropped"][key] == 0.0


def test_corrupt_quiet_dropped_stores_a_cleaned_copy_not_the_old_values(sandbox):
    # The doc (Clearing an unusable host-lock state) says exactly this: usable numbers keep their
    # value as floats, a bad one is stored as 0.0, quiet_reason is cut to 120 characters.
    _write_state({"quiet_until": BIG, "quiet_set_at": T0 + 10 ** 8, "quiet_reason": "r" * 300})
    hl.quiet_until()
    note = hl._load()["corrupt_quiet_dropped"]
    assert note == {"at": T0, "quiet_set_at": float(T0 + 10 ** 8), "quiet_until": 0.0, "quiet_reason": "r" * 120}
    assert "quiet_until" not in hl._load() and "quiet_set_at" not in hl._load()
    _write_state({"quiet_until": "soon", "quiet_set_at": float("nan")})
    hl.quiet_until()
    note = hl._load()["corrupt_quiet_dropped"]
    assert note["quiet_until"] == 0.0 and note["quiet_set_at"] == 0.0 and note["quiet_reason"] == ""


def _bad_pending_lock(kind):
    d = Path(os.environ["HOST_LOCK_DIR"])
    p = d / hl.PENDING_LOCK_NAME
    target = d / "elsewhere.txt"
    if kind == "symlink":
        target.write_text("keep me")
        p.symlink_to(target)
    elif kind == "fifo":
        os.mkfifo(p)
    else:
        p.mkdir()
    return d, p, target


def _is_kind(p, kind):
    return {"symlink": p.is_symlink, "dir": lambda: p.is_dir() and not p.is_symlink(),
            "fifo": lambda: stat.S_ISFIFO(os.lstat(p).st_mode)}[kind]()


def _lock_words(kind):
    base = "refused-release-pending.lock is a symlink" if kind == "symlink" \
        else "refused-release-pending.lock is not a regular file"
    return f"{base}; {hl.STATE_HELP}"


@pytest.mark.parametrize("kind", ["symlink", "fifo", "dir"])
def test_bad_pending_lock_release_keeps_the_reservation_and_reserve_fails_closed(sandbox, capsys, kind):
    # Every claim in docs/deploy-dreamhost.md, "If refused-release-pending.lock is not a regular file".
    res = hl.reserve_refused_probes("platform.example")
    assert res.ok
    d, p, target = _bad_pending_lock(kind)
    fh = _hold_lock()  # the probe lock stays busy, so the release needs the pending file
    try:
        assert run_quickly(lambda: hl.release_refused_probes(res, wait=0.01)) is False  # never opens a FIFO
    finally:
        fh.close()
    err = capsys.readouterr().err
    assert f"reservation kept (NotRegularFile: {_lock_words(kind)})" in err
    assert "recorded as pending" not in err and "the next run undoes it" not in err
    assert hl.STATE_HELP in err
    assert not (d / hl.RELEASE_PENDING_NAME).exists()
    assert _is_kind(p, kind)  # left alone
    if kind == "symlink":
        assert target.read_text() == "keep me"  # not followed, not chmod'd, not written
    assert hl._load()[hl.REFUSED_PROBES_LAST_KEY]["platform.example"] == T0  # kept: the cap clears by itself
    sandbox[0] = T0 + 3601
    assert hl.reserve_refused_probes("platform.example").ok  # the timed exit for this branch


@pytest.mark.parametrize("kind", ["symlink", "fifo", "dir"])
def test_bad_pending_lock_with_a_pending_file_blocks_reserve_until_cleared_per_the_doc(sandbox, kind):
    res = hl.reserve_refused_probes("platform.example")
    assert res.ok
    d = Path(os.environ["HOST_LOCK_DIR"])
    (d / hl.RELEASE_PENDING_NAME).write_text(json.dumps({"platform.example": {"at": T0, "prev": None}}))
    d, p, target = _bad_pending_lock(kind)
    sandbox[0] = T0 + 3601  # past the cap, so only the bad lock can refuse
    out = run_quickly(lambda: hl.reserve_refused_probes("platform.example"))
    assert not out.ok and f"host lock state unusable (NotRegularFile: {_lock_words(kind)}), refused probes fail closed" in out.reason
    assert hl.STATE_HELP in out.reason
    sandbox[0] = T0 + 10 ** 6  # no timed exit: still refused a long time later
    assert not hl.reserve_refused_probes("platform.example").ok
    assert (d / hl.RELEASE_PENDING_NAME).exists()  # left as it was
    sandbox[0] = T0 + 10  # inside the cap: the clock alone still says capped
    # the check applies the pending file in memory without the pending lock, so it can say not capped
    # while the reserve still refuses (the doc claim). At T0+10**6 the clock alone would already say not capped.
    assert hl.refused_probes_check("platform.example") == (False, "")
    assert hl.main(["status"]) == 0
    p.rename(d / (hl.PENDING_LOCK_NAME + ".bad"))  # the doc: move it aside
    assert hl.reserve_refused_probes("platform.example").ok
    assert not (d / hl.RELEASE_PENDING_NAME).exists()  # consumed
    assert stat.S_ISREG(os.lstat(d / hl.PENDING_LOCK_NAME).st_mode)  # a fresh regular lock


@pytest.mark.parametrize("kind", ["symlink", "fifo", "dir"])
def test_bad_pending_lock_is_not_touched_when_there_is_no_pending_file(sandbox, kind):
    Path(os.environ["HOST_LOCK_DIR"]).mkdir(mode=0o700)
    _bad_pending_lock(kind)
    sandbox[0] = T0
    assert run_quickly(lambda: hl.reserve_refused_probes("platform.example")).ok
    assert hl.refused_probes_check("platform.example")[0] is True  # capped by its own send, not the lock
    assert hl.main(["status"]) == 0
