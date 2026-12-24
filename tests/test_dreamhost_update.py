"""d1: deploy/dreamhost/update.sh, the server-side pull of one reviewed SHA over HTTPS.

Offline. Each test builds a throwaway origin repo in tmp_path and serves it with git smart HTTP
(git http-backend behind a tiny WSGI server on 127.0.0.1 that demands Basic auth with a fake
token), then runs update.sh as the shell user would on DreamHost. Nothing leaves the box.
"""
import base64
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

import pytest

from platform_app import BASE_DIR

SCRIPT = Path(BASE_DIR) / "deploy" / "dreamhost" / "update.sh"
TOKEN = "fake-read-only-token-d1-0123456789abcdef"

OLD_REV, NEW_REV = "0036_base", "0037_next"
DECOY_REV = "0099_decoy"
# The decoy line is not a revision declaration; the anchored grep must not match it.
OLD_MIGRATION = f"revision = '{OLD_REV}'\ndown_revision = None\nx_revision = '{DECOY_REV}'\n"
NEW_MIGRATION = f"revision = '{NEW_REV}'\ndown_revision = '{OLD_REV}'\n"

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def _backend_app(project_root, seen):
    """WSGI app: check Basic auth for the fake token, then hand the request to git http-backend."""
    want = "Basic " + base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()

    def app(environ, start_response):
        seen.append(environ.get("PATH_INFO", "") + "?" + environ.get("QUERY_STRING", ""))
        if environ.get("HTTP_AUTHORIZATION") != want:
            start_response("401 Unauthorized", [("WWW-Authenticate", 'Basic realm="test"'),
                                                ("Content-Length", "0")])
            return [b""]
        length = int(environ.get("CONTENT_LENGTH") or 0)
        body = environ["wsgi.input"].read(length) if length else b""
        env = {
            "PATH": os.environ["PATH"], "GIT_PROJECT_ROOT": str(project_root),
            "GIT_HTTP_EXPORT_ALL": "1", "REQUEST_METHOD": environ["REQUEST_METHOD"],
            "PATH_INFO": environ.get("PATH_INFO", ""), "QUERY_STRING": environ.get("QUERY_STRING", ""),
            "CONTENT_TYPE": environ.get("CONTENT_TYPE", ""), "CONTENT_LENGTH": str(len(body)),
            "REMOTE_USER": "x-access-token", "REMOTE_ADDR": "127.0.0.1",
        }
        if environ.get("HTTP_GIT_PROTOCOL"):
            env["GIT_PROTOCOL"] = environ["HTTP_GIT_PROTOCOL"]
        out = subprocess.run(["git", "http-backend"], input=body, env=env, capture_output=True,
                             check=True).stdout
        head, _, payload = out.partition(b"\r\n\r\n")
        status, headers = "200 OK", []
        for line in head.decode().split("\r\n"):
            key, _, value = line.partition(":")
            if key.lower() == "status":
                status = value.strip()
            elif key:
                headers.append((key, value.strip()))
        start_response(status, headers)
        return [payload]

    return app


class Origin:
    """A work repo with commits on main and a side branch, served over HTTP from a bare copy."""

    def __init__(self, tmp_path):
        self.work = tmp_path / "work"
        self.served = tmp_path / "served"
        self.served.mkdir()
        self.bare = self.served / "platform-base.git"
        self.work.mkdir()
        _git(self.work, "init", "-q", "-b", "main")
        _git(self.work, "config", "user.email", "t@local")
        _git(self.work, "config", "user.name", "t")
        self.commit("requirements.txt", "flask\n")
        Path(self.work, "deploy", "dreamhost").mkdir(parents=True)
        self.commit("deploy/dreamhost/requirements-dreamhost.txt", "flup\n")
        Path(self.work, "migrations", "versions").mkdir(parents=True)
        self.commit("migrations/versions/0036_base.py", OLD_MIGRATION)
        self.first = _git(self.work, "rev-parse", "HEAD")
        self.commit("migrations/versions/0037_next.py", NEW_MIGRATION)
        self.second = self.commit("app.txt", "v2\n")
        _git(self.work, "checkout", "-q", "-b", "side")
        self.side = self.commit("side.txt", "not reviewed\n")
        _git(self.work, "checkout", "-q", "main")
        subprocess.run(["git", "clone", "-q", "--bare", str(self.work), str(self.bare)], check=True)
        self.seen = []
        self.server = make_server("127.0.0.1", 0, _backend_app(self.served, self.seen),
                                  server_class=WSGIServer, handler_class=_QuietHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/platform-base.git"

    def commit(self, name, text):
        Path(self.work, name).write_text(text)
        _git(self.work, "add", name)
        _git(self.work, "commit", "-q", "-m", f"add {name}")
        return _git(self.work, "rev-parse", "HEAD")

    def push_main(self, name, text):
        sha = self.commit(name, text)
        _git(self.work, "push", "-q", str(self.bare), "main")
        return sha

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def origin(tmp_path):
    o = Origin(tmp_path)
    yield o
    o.close()


@pytest.fixture
def server_home(tmp_path):
    home = tmp_path / "home"
    data = home / "platform-data"
    data.mkdir(parents=True)
    data.chmod(0o700)
    token = data / "github-token"
    token.write_text(TOKEN + "\n")
    token.chmod(0o600)
    web = home / "platform.sourflour.org"
    web.mkdir()
    (web / "dispatch.fcgi").write_text("#!/bin/sh\n")
    os.utime(web / "dispatch.fcgi", (1_000_000_000, 1_000_000_000))
    return home


def _fake_venv(home, fail=None, fail_in=None, slow_pip=False, slow_backup=False):
    """pip and flask that record their calls; python is the real one (for the sqlite backup).

    fail="flask" makes every db upgrade fail; fail_in="<sha>" makes it fail only in that release,
    the way Alembic says "Can't locate revision" when old code meets a newer database."""
    venv = home / "venv-platform" / "bin"
    venv.mkdir(parents=True, exist_ok=True)
    calls = home / "calls.log"
    for tool in ("pip", "flask"):
        exit_code = 1 if fail == tool else 0
        guard = ""
        if tool == "flask" and fail_in:
            guard = (f'case "$(pwd)" in *{fail_in}*) echo "Can\'t locate revision identified by '
                     f'\'0036\'" >&2; exit 1;; esac\n')
        if tool == "pip" and slow_pip == "tree":
            # Like a pip build: a grandchild in the same process group as pip.
            guard = f"sleep 30 &\necho $! > {home}/pip.child\necho $$ > {home}/pip.pid\nwait\n"
        elif tool == "pip" and slow_pip:
            guard = f"echo $$ > {home}/pip.pid\nexec sleep 30\n"
        script = venv / tool
        script.write_text(f'#!/bin/sh\necho "{tool} $* cwd=$(pwd) env=$ENV_FILE '
                          f'link=$(readlink {home}/platform-base)" >> {calls}\n{guard}exit {exit_code}\n')
        script.chmod(0o755)
    if slow_backup or not (venv / "python").exists():
        # A wrapper, not a symlink, so the real venv's packages (SQLAlchemy, psycopg) load.
        slow = (f'case "$*" in *src.backup*) echo $$ > {home}/backup.pid; exec sleep 30;; esac\n'
                if slow_backup else "")
        (venv / "python").write_text(f'#!/bin/sh\n{slow}exec {sys.executable} "$@"\n')
        (venv / "python").chmod(0o755)
    return calls


def _db_line(home, path=None):
    return f"DATABASE_URL=sqlite:///{path or home / 'platform-data' / 'platform.db'}\n"


def _settings_file(home):
    env_file = home / "platform-data" / "platform.env"
    env_file.write_text("SECRET_KEY=x\n" + _db_line(home))
    env_file.chmod(0o600)
    return env_file


def _make_db(home, rev=OLD_REV, path=None):
    db = path or home / "platform-data" / "platform.db"
    con = sqlite3.connect(db)
    con.execute("create table if not exists t (v text)")
    con.execute("insert into t values ('kept')")
    if rev is not None:
        con.execute("create table if not exists alembic_version (version_num varchar(32) not null)")
        con.execute("delete from alembic_version")
        con.execute("insert into alembic_version values (?)", (rev,))
    con.commit()
    con.close()
    return db


def _set_rev(home, rev, path=None):
    db = path or home / "platform-data" / "platform.db"
    con = sqlite3.connect(db)
    con.execute("update alembic_version set version_num = ?", (rev,))
    con.commit()
    con.close()


def _db_rev(home):
    con = sqlite3.connect(home / "platform-data" / "platform.db")
    rev = con.execute("select version_num from alembic_version").fetchone()[0]
    con.close()
    return rev


def _backups(home):
    folder = home / "platform-data" / "backups"
    return sorted(folder.iterdir()) if folder.exists() else []


def _calls(home):
    path = home / "calls.log"
    return path.read_text().splitlines() if path.exists() else []


def _live_site(origin, home):
    """First install at origin.first, then settings, a database and a fake venv: a live site."""
    assert _run(home, origin.url, origin.first).returncode == 0
    _settings_file(home)
    _make_db(home)


def _set_repo_url(home, url):
    """update.sh has no default repo: the URL must be a line in platform.env."""
    env_file = home / "platform-data" / "platform.env"
    lines = env_file.read_text().splitlines() if env_file.exists() else []
    lines = [ln for ln in lines if not ln.startswith("PLATFORM_REPO_URL=")]
    env_file.write_text("\n".join([*lines, f"PLATFORM_REPO_URL={url}"]) + "\n")
    env_file.chmod(0o600)


def _env(home, origin_url, env_extra):
    script = home / "update.sh"
    if not script.exists():
        shutil.copy(SCRIPT, script)
        script.chmod(0o700)
    if env_extra.pop("_write_url", True):
        _set_repo_url(home, origin_url)
    env = {k: v for k, v in os.environ.items()
           if "proxy" not in k.lower() and k not in ("DATABASE_URL", "PLATFORM_REPO_URL",
                                                          "PLATFORM_GIT_STALL_SECONDS")}
    env.update({"HOME": str(home), "NO_PROXY": "127.0.0.1",
                "GIT_CONFIG_GLOBAL": "/dev/null", "PLATFORM_TEST_ALLOW_LOOPBACK_HTTP": "1"})
    env.update(env_extra)
    return script, env


# A normal run takes about 0.1s. The cap only stops a real hang; it has headroom for a loaded box
# (chain7 hit 60s once under a global OOM), and a hit says what update.sh last logged.
RUN_TIMEOUT = 180


def _run(home, origin_url, *args, **env_extra):
    script, env = _env(home, origin_url, env_extra)
    try:
        return subprocess.run(["bash", str(script), *args], env=env, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=RUN_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        pytest.fail(f"update.sh ran over {RUN_TIMEOUT}s; update.log:\n{_log(home)}\n"
                    f"stdout: {exc.stdout!r}\nstderr: {exc.stderr!r}")


def _default_signals():
    """make, nohup and a backgrounded chain start pytest with INT, QUIT and HUP ignored, and a
    non-interactive bash cannot trap a signal that was ignored at entry. Cron starts update.sh
    with them at default, so the signal tests do too (chain12: INT tests hung only under STRICT)."""
    import signal
    for sig in (signal.SIGINT, signal.SIGQUIT, signal.SIGHUP):
        signal.signal(sig, signal.SIG_DFL)


def _start(home, origin_url, *args, **env_extra):
    script, env = _env(home, origin_url, env_extra)
    return subprocess.Popen(["bash", str(script), *args], env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, preexec_fn=_default_signals)


def _out(proc):
    return proc.stdout + proc.stderr


def _log(home):
    path = home / "platform-data" / "update.log"
    return path.read_text() if path.exists() else ""


def _msgs(proc, home):
    """REFUSED and FAILED lines go to stderr; routine lines only to update.log."""
    return proc.stderr + _log(home)


def _pin(home, sha, mode=0o600):
    pin = home / "platform-data" / "deploy-sha"
    pin.write_text(sha + "\n")
    pin.chmod(mode)
    return pin


def _nothing_changed(home, origin):
    assert origin.seen == []  # no fetch
    assert not (home / ".platform-base-cache.git").exists()
    assert not (home / "platform-data" / "update.lock").exists()
    assert not (home / "platform-data" / "update.lock.d").exists()
    assert not (home / "platform-data" / "update.failed").exists()
    assert not (home / "releases").exists()
    assert not (home / "platform-base").exists() and not (home / "platform-base").is_symlink()


def test_no_pin_and_no_argument_refuses_and_changes_nothing(origin, server_home):
    proc = _run(server_home, origin.url)
    assert proc.returncode != 0
    assert "no pin, nothing deployed" in proc.stderr.splitlines()
    _nothing_changed(server_home, origin)
    fcgi = server_home / "platform.sourflour.org" / "dispatch.fcgi"
    assert os.stat(fcgi).st_mtime == 1_000_000_000


def test_no_pin_never_deploys_main_even_after_a_deploy(origin, server_home):
    assert _run(server_home, origin.url, origin.first).returncode == 0
    origin.seen.clear()
    proc = _run(server_home, origin.url)
    assert proc.returncode != 0 and "no pin, nothing deployed" in proc.stderr.splitlines()
    assert origin.seen == []
    assert os.readlink(server_home / "platform-base") == str(server_home / "releases" / origin.first)
    assert not (server_home / "releases" / origin.second).exists()


def test_first_run_deploys_pinned_sha_and_swaps_symlink(origin, server_home):
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 0, _out(proc)
    link = server_home / "platform-base"
    assert link.is_symlink()
    assert os.readlink(link) == str(server_home / "releases" / origin.second)
    assert (link / "app.txt").read_text() == "v2\n"
    assert (link / ".release-sha").read_text().strip() == origin.second
    assert not (link / ".git").exists()  # a git archive, not a checkout
    assert "first install" in _msgs(proc, server_home)
    assert os.stat(server_home / "platform.sourflour.org" / "dispatch.fcgi").st_mtime > 1_000_000_000


def test_token_never_in_output_log_url_or_cache(origin, server_home):
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 0, _out(proc)
    assert any("git-upload-pack" in s for s in origin.seen)  # the authenticated fetch happened
    log = (server_home / "platform-data" / "update.log").read_text()
    assert TOKEN not in _out(proc) and TOKEN not in log
    cache = server_home / ".platform-base-cache.git"
    for path in cache.rglob("*"):
        if path.is_file() and path.stat().st_size < 1_000_000:
            assert TOKEN.encode() not in path.read_bytes(), path


def test_wrong_token_fails_without_echoing_it(origin, server_home):
    (server_home / "platform-data" / "github-token").write_text("wrong-token-value-xyz\n")
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 1
    assert "could not fetch main" in _msgs(proc, server_home)
    assert "wrong-token-value-xyz" not in _out(proc)
    assert not (server_home / "platform-base").exists()


@pytest.fixture
def stalled_port():
    """Accepts connections, then never answers: a hung remote (http) or TLS handshake (https)."""
    import socket
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(8)
    conns, stop = [], threading.Event()

    def serve():
        sock.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = sock.accept()
            except OSError:
                continue
            conns.append(conn)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield sock.getsockname()[1]
    stop.set()
    thread.join(2)
    for conn in conns:
        conn.close()
    sock.close()


def test_stalled_remote_fails_fast_instead_of_hanging(origin, server_home, stalled_port):
    """A stalled http remote is stopped quickly: either git's 2s low speed limit
    or the 6s timeout backstop. On a loaded box the backstop can fire first."""
    import time
    _pin(server_home, origin.second)
    start = time.monotonic()
    proc = _run(server_home, f"http://127.0.0.1:{stalled_port}/platform-base.git",
                PLATFORM_GIT_STALL_SECONDS="2")
    elapsed = time.monotonic() - start
    assert proc.returncode == 1, _out(proc)
    assert "could not fetch main" in proc.stderr
    # Either git's own 2s low speed limit fired, or the 6s backstop did.
    if "did not finish within" in proc.stderr:
        assert "did not finish within 6 seconds" in proc.stderr, _out(proc)
    assert elapsed < 30, elapsed
    assert not (server_home / "platform-base").exists()
    assert not (server_home / "platform-data" / "update.failed").exists()


def test_stalled_tls_handshake_is_stopped_by_the_timeout(origin, server_home, stalled_port):
    """https to a socket that never answers the handshake: curl's low speed limit does not
    apply there (its own connect timeout is 300s), so timeout stops the fetch at 3 x 2s."""
    import time
    _pin(server_home, origin.second)
    start = time.monotonic()
    proc = _run(server_home, f"https://127.0.0.1:{stalled_port}/platform-base.git",
                PLATFORM_GIT_STALL_SECONDS="2", PLATFORM_TEST_ALLOW_LOOPBACK_HTTP="")
    elapsed = time.monotonic() - start
    assert proc.returncode == 1, _out(proc)
    assert "could not fetch main" in proc.stderr
    assert "did not finish within 6 seconds" in proc.stderr
    assert elapsed < 30, elapsed
    assert not (server_home / "platform-base").exists()
    assert not (server_home / "platform-data" / "update.failed").exists()
    # The lock is free again: the next run deploys.
    proc = _run(server_home, origin.url)
    assert proc.returncode == 0, _out(proc)
    assert os.readlink(server_home / "platform-base").endswith(origin.second)


def test_missing_timeout_refuses_before_anything_changes(origin, server_home, tmp_path):
    """A PATH with every usual tool except timeout."""
    bin_dir = tmp_path / "no-timeout-bin"
    bin_dir.mkdir()
    for folder in os.environ["PATH"].split(os.pathsep):
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            target = os.path.join(folder, name)
            if name != "timeout" and not (bin_dir / name).exists() and os.access(target, os.X_OK):
                (bin_dir / name).symlink_to(target)
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, PATH=str(bin_dir))
    assert proc.returncode == 1 and "timeout (GNU coreutils) is missing" in proc.stderr
    _nothing_changed(server_home, origin)


BAD_STALL_VALUES = ["0", "abc", "10000", "5s", "-1", "0120", " 120", "120 ", "1e3",
                    "\u0661\u0662\u0660", "\uff11\uff12\uff10", "12\u0663"]


@pytest.mark.parametrize("value", [*BAD_STALL_VALUES, ""])
def test_bad_stall_seconds_refuses(origin, server_home, value):
    """From the environment; an exported empty value is refused, not taken as 120."""
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, PLATFORM_GIT_STALL_SECONDS=value)
    assert proc.returncode == 1 and "PLATFORM_GIT_STALL_SECONDS" in proc.stderr, _out(proc)
    _nothing_changed(server_home, origin)


def _stall_line(home, line, origin_url):
    env_file = home / "platform-data" / "platform.env"
    env_file.write_text(f"SECRET_KEY=x\nPLATFORM_REPO_URL={origin_url}\n{line}\n")
    env_file.chmod(0o600)


@pytest.mark.parametrize("reader", ["dotenv", "strict"])
@pytest.mark.parametrize("line", [
    "PLATFORM_GIT_STALL_SECONDS=",
    "export PLATFORM_GIT_STALL_SECONDS=",
    "PLATFORM_GIT_STALL_SECONDS=0120",
    "PLATFORM_GIT_STALL_SECONDS='1e3'",
    "PLATFORM_GIT_STALL_SECONDS=abc",
    "PLATFORM_GIT_STALL_SECONDS=\u0661\u0662\u0660",
])
def test_bad_stall_seconds_in_platform_env_refuses(origin, server_home, reader, line):
    if reader == "dotenv":
        _fake_venv(server_home)
    _stall_line(server_home, line, origin.url)
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, _write_url=False)
    assert proc.returncode == 1 and "PLATFORM_GIT_STALL_SECONDS" in proc.stderr, _out(proc)
    _nothing_changed(server_home, origin)


@pytest.mark.parametrize("reader", ["dotenv", "strict"])
def test_platform_env_stall_seconds_wins_over_the_environment(origin, server_home, reader):
    if reader == "dotenv":
        _fake_venv(server_home)
    _stall_line(server_home, "PLATFORM_GIT_STALL_SECONDS=abc", origin.url)
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, _write_url=False, PLATFORM_GIT_STALL_SECONDS="5")
    assert proc.returncode == 1, _out(proc)
    assert f"PLATFORM_GIT_STALL_SECONDS from {server_home}/platform-data/platform.env" in proc.stderr
    # A good line in the file is used even when the environment holds a bad value.
    _stall_line(server_home, "export PLATFORM_GIT_STALL_SECONDS=30", origin.url)
    proc = _run(server_home, origin.url, _write_url=False, PLATFORM_GIT_STALL_SECONDS="")
    assert proc.returncode == 0, _out(proc)
    assert os.readlink(server_home / "platform-base").endswith(origin.second)


def test_stall_seconds_from_platform_env_reach_git(origin, server_home, stalled_port):
    """With no environment value, a 2s line in platform.env (not the 120s default) stops a stall."""
    import time
    _fake_venv(server_home)
    _stall_line(server_home, "PLATFORM_GIT_STALL_SECONDS=2",
                f"http://127.0.0.1:{stalled_port}/platform-base.git")
    _pin(server_home, origin.second)
    start = time.monotonic()
    proc = _run(server_home, origin.url, _write_url=False)
    elapsed = time.monotonic() - start
    assert proc.returncode == 1 and "could not fetch main" in proc.stderr, _out(proc)
    assert elapsed < 30, elapsed


def _stdin_spy(home):
    """A git on PATH that records what its stdin is, then runs the real git."""
    real = shutil.which("git")
    spy_dir = home / "spy-bin"
    spy_dir.mkdir()
    record = home / "git-stdin.log"
    (spy_dir / "git").write_text(
        f'#!/bin/sh\necho "$(readlink /proc/$$/fd/0) $*" >> {record}\nexec {real} "$@"\n')
    (spy_dir / "git").chmod(0o755)
    return spy_dir, record


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc")
def test_git_fetch_stdin_is_dev_null_not_the_callers(origin, server_home):
    """The caller's stdin is an open pipe; the remote git must get /dev/null instead. This fails
    whenever git would get the caller's pipe: a `<&0` on the fetch, or a foreground fetch without
    </dev/null. (The fetch now runs with &, where bash itself gives it /dev/null, so dropping
    only the explicit </dev/null is caught by bash, not by this test.)"""
    spy_dir, record = _stdin_spy(server_home)
    _pin(server_home, origin.second)
    script, env = _env(server_home, origin.url, {})
    env["PATH"] = f"{spy_dir}{os.pathsep}{env['PATH']}"
    proc = subprocess.Popen(["bash", str(script)], env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        out, err = proc.communicate(timeout=RUN_TIMEOUT)
    finally:
        proc.kill() if proc.poll() is None else None
    assert proc.returncode == 0, out + err
    assert os.readlink(server_home / "platform-base").endswith(origin.second)
    fetches = [ln for ln in record.read_text().splitlines() if " fetch " in ln]
    assert len(fetches) == 1, record.read_text()
    assert fetches[0].split(" ", 1)[0] == "/dev/null", fetches[0]


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc")
def test_fetch_passes_git_low_speed_limit(origin, server_home):
    """The stall test accepts either stop path, so pin the low speed limit here: the fetch must
    hand git http.lowSpeedLimit=1 and http.lowSpeedTime=PLATFORM_GIT_STALL_SECONDS."""
    spy_dir, record = _stdin_spy(server_home)
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, PATH=f"{spy_dir}{os.pathsep}{os.environ['PATH']}",
                PLATFORM_GIT_STALL_SECONDS="7")
    assert proc.returncode == 0, _out(proc)
    fetches = [ln for ln in record.read_text().splitlines() if " fetch " in ln]
    assert fetches, record.read_text()
    for ln in fetches:
        assert " -c http.lowSpeedLimit=1 " in ln, ln
        assert " -c http.lowSpeedTime=7 " in ln, ln


def test_second_cron_run_is_a_no_op(origin, server_home):
    _pin(server_home, origin.second)
    assert _run(server_home, origin.url).returncode == 0
    releases = sorted(p.name for p in (server_home / "releases").iterdir())
    proc = _run(server_home, origin.url)
    assert proc.returncode == 0, _out(proc)
    assert "already at " + origin.second in _msgs(proc, server_home)
    assert sorted(p.name for p in (server_home / "releases").iterdir()) == releases


def test_new_main_commit_waits_for_a_new_pin(origin, server_home):
    _pin(server_home, origin.second)
    assert _run(server_home, origin.url).returncode == 0
    third = origin.push_main("app.txt", "v3\n")
    proc = _run(server_home, origin.url)  # cron after main moved: still the pinned SHA
    assert proc.returncode == 0 and "already at " + origin.second in _msgs(proc, server_home)
    assert not (server_home / "releases" / third).exists()
    _settings_file(server_home)
    _make_db(server_home)
    _fake_venv(server_home)
    _pin(server_home, third)  # Danny approves the new SHA
    proc = _run(server_home, origin.url)
    assert proc.returncode == 0, _out(proc)
    assert os.readlink(server_home / "platform-base") == str(server_home / "releases" / third)
    assert (server_home / "releases" / origin.second / "app.txt").read_text() == "v2\n"
    assert f"previous {server_home / 'releases' / origin.second}" in _msgs(proc, server_home)


@pytest.mark.parametrize("mode", [0o640, 0o644, 0o604, 0o400, 0o700])
def test_token_file_mode_other_than_600_refuses(origin, server_home, mode):
    (server_home / "platform-data" / "github-token").chmod(mode)
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 1
    assert "must be mode 600" in _msgs(proc, server_home)
    assert origin.seen == []  # refused before any network call


def test_missing_token_file_refuses(origin, server_home):
    (server_home / "platform-data" / "github-token").unlink()
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 1 and "is missing" in _msgs(proc, server_home)


def test_symlinked_token_file_refuses(origin, server_home, tmp_path):
    real = tmp_path / "elsewhere"
    real.write_text(TOKEN)
    real.chmod(0o600)
    token = server_home / "platform-data" / "github-token"
    token.unlink()
    token.symlink_to(real)
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 1 and "is a symlink" in _msgs(proc, server_home)


def test_empty_token_file_refuses(origin, server_home):
    (server_home / "platform-data" / "github-token").write_text("")
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 1 and "is empty" in _msgs(proc, server_home)


def test_token_file_owned_by_someone_else_refuses(origin, server_home, tmp_path):
    # Fake stat so the file looks owned by another uid; everything else is the real script.
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    real_stat = shutil.which("stat")
    target = server_home / "platform-data" / "github-token"
    (fakebin / "stat").write_text(
        f'#!/bin/sh\nif [ "$1" = "-c" ] && [ "$2" = "%u" ] && [ "$3" = "{target}" ]; then echo 99999; exit 0; fi\n'
        f'exec {real_stat} "$@"\n')
    (fakebin / "stat").chmod(0o755)
    proc = _run(server_home, origin.url, origin.second, PATH=f"{fakebin}:{os.environ['PATH']}")
    assert proc.returncode == 1 and "token file" in proc.stderr and "not owned by this user" in proc.stderr


@pytest.mark.parametrize("mode", [0o620, 0o602, 0o622, 0o666, 0o660])
def test_pin_writable_by_group_or_others_refuses(origin, server_home, mode):
    _pin(server_home, origin.second, mode)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 1 and "writable by group or others" in _msgs(proc, server_home)
    _nothing_changed(server_home, origin)


@pytest.mark.parametrize("mode", [0o600, 0o644, 0o400])
def test_pin_readable_but_not_writable_by_others_is_fine(origin, server_home, mode):
    _pin(server_home, origin.second, mode)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 0, _out(proc)


def test_symlinked_pin_refuses(origin, server_home, tmp_path):
    real = tmp_path / "pin-elsewhere"
    real.write_text(origin.second + "\n")
    real.chmod(0o600)
    (server_home / "platform-data" / "deploy-sha").symlink_to(real)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 1 and "pin file" in _msgs(proc, server_home) and "is a symlink" in _msgs(proc, server_home)
    _nothing_changed(server_home, origin)


def test_pin_that_is_not_a_regular_file_refuses(origin, server_home):
    folder = server_home / "platform-data" / "deploy-sha"
    folder.mkdir()
    folder.chmod(0o700)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 1 and "is not a regular file" in _msgs(proc, server_home)
    _nothing_changed(server_home, origin)


def test_pin_owned_by_someone_else_refuses(origin, server_home, tmp_path):
    _pin(server_home, origin.second)
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    real_stat = shutil.which("stat")
    target = server_home / "platform-data" / "deploy-sha"
    (fakebin / "stat").write_text(
        f'#!/bin/sh\nif [ "$1" = "-c" ] && [ "$2" = "%u" ] && [ "$3" = "{target}" ]; then echo 99999; exit 0; fi\n'
        f'exec {real_stat} "$@"\n')
    (fakebin / "stat").chmod(0o755)
    proc = _run(server_home, origin.url, PATH=f"{fakebin}:{os.environ['PATH']}")
    assert proc.returncode == 1 and "pin file" in _msgs(proc, server_home) and "not owned by this user" in _msgs(proc, server_home)
    _nothing_changed(server_home, origin)


@pytest.mark.parametrize("content", ["", "main", "abc123", "HEAD"])
def test_pin_without_a_full_sha_refuses(origin, server_home, content):
    _pin(server_home, content)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 1 and "full 40 character" in _msgs(proc, server_home)
    _nothing_changed(server_home, origin)


def test_pin_off_main_refuses(origin, server_home):
    _pin(server_home, origin.side)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 1 and "was not found in the fetched main" in _msgs(proc, server_home)
    assert not (server_home / "platform-base").exists()


def test_argument_sha_older_main_commit_deploys(origin, server_home):
    proc = _run(server_home, origin.url, origin.first)
    assert proc.returncode == 0, _out(proc)
    assert os.readlink(server_home / "platform-base") == str(server_home / "releases" / origin.first)
    assert not (server_home / "platform-base" / "app.txt").exists()


def test_pin_file_sha_is_used(origin, server_home):
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 0, _out(proc)
    assert os.readlink(server_home / "platform-base").endswith(origin.first)
    assert "deploy-sha" in _msgs(proc, server_home)


@pytest.mark.parametrize("bad", ["abc123", "HEAD", "main", "0" * 39, "g" * 40])
def test_short_or_symbolic_sha_refuses(origin, server_home, bad):
    proc = _run(server_home, origin.url, bad)
    assert proc.returncode == 1
    assert "full 40 character" in _msgs(proc, server_home)
    assert not (server_home / "platform-base").exists()


def test_uppercase_sha_refuses(origin, server_home):
    proc = _run(server_home, origin.url, origin.second.upper())
    assert proc.returncode == 1 and "full 40 character" in _msgs(proc, server_home)


def test_unknown_sha_refuses(origin, server_home):
    proc = _run(server_home, origin.url, "1" * 40)
    assert proc.returncode == 1
    assert "was not found in the fetched main" in _msgs(proc, server_home)
    assert not (server_home / "platform-base").exists()


def test_side_branch_sha_is_never_fetched_or_deployed(origin, server_home):
    proc = _run(server_home, origin.url, origin.side)
    assert proc.returncode == 1
    assert "was not found in the fetched main" in _msgs(proc, server_home)
    assert not (server_home / "releases" / origin.side).exists()


def test_side_commit_present_in_cache_but_off_main_refuses(origin, server_home):
    # Even if an unreviewed commit is already in the local cache, it must be on main.
    cache = server_home / ".platform-base-cache.git"
    subprocess.run(["git", "init", "-q", "--bare", str(cache)], check=True)
    subprocess.run(["git", "-C", str(cache), "fetch", "-q", str(origin.bare), "side:refs/heads/side"],
                   check=True)
    proc = _run(server_home, origin.url, origin.side)
    assert proc.returncode == 1 and "is not on main" in _msgs(proc, server_home)


@pytest.mark.parametrize("url, problem", [
    ("ssh://git@example.com/x.git", "must be https://"),
    ("git@example.com:x.git", "must be https://"),
    ("https://user:tok@example.com/x.git", "must not carry a user or token"),
    ("http://example.com/x.git", "must be https://"),
    ("file:///tmp/x.git", "must be https://"),
])
def test_bad_repo_url_refuses(server_home, url, problem):
    proc = _run(server_home, url, "1" * 40)
    assert proc.returncode == 1 and problem in _msgs(proc, server_home)


@pytest.mark.parametrize("line", [
    "PLATFORM_REPO_URL=https://127.0.0.1:9/platform base.git",
    'PLATFORM_REPO_URL="https://127.0.0.1:9/platform\\tbase.git"',
])
def test_repo_url_with_whitespace_refuses(origin, server_home, line):
    """dotenv keeps an inner space (or a quoted \\t), so update.sh itself must refuse it."""
    _fake_venv(server_home)
    _write_settings(server_home, line)
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, _write_url=False)
    assert proc.returncode == 1 and "contains spaces" in proc.stderr, _out(proc)
    _nothing_changed(server_home, origin)


@pytest.mark.parametrize("key, lines", [
    ("PLATFORM_REPO_URL", ["PLATFORM_REPO_URL={url}", "PLATFORM_REPO_URL={url}"]),
    ("PLATFORM_REPO_URL", ["PLATFORM_REPO_URL={url}", "export PLATFORM_REPO_URL = {url}"]),
    ("DATABASE_URL", ["PLATFORM_REPO_URL={url}", "DATABASE_URL=sqlite:////a.db",
                      "  DATABASE_URL=sqlite:////b.db"]),
    ("PLATFORM_GIT_STALL_SECONDS", ["PLATFORM_REPO_URL={url}", "PLATFORM_GIT_STALL_SECONDS=5",
                                    "PLATFORM_GIT_STALL_SECONDS=6"]),
])
def test_strict_reader_refuses_a_repeated_key(origin, server_home, key, lines):
    """Before the venv exists dotenv cannot say which repeat wins, so the strict reader refuses."""
    _write_settings(server_home, *(ln.format(url=origin.url) for ln in lines))
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, _write_url=False)
    assert proc.returncode == 1, _out(proc)
    assert f"{key} appears more than once" in proc.stderr
    _nothing_changed(server_home, origin)


def test_loopback_http_needs_the_test_flag(origin, server_home):
    proc = _run(server_home, origin.url, origin.second, PLATFORM_TEST_ALLOW_LOOPBACK_HTTP="")
    assert proc.returncode == 1 and "must be https://" in _msgs(proc, server_home)
    assert origin.seen == []


def test_held_flock_makes_second_run_a_no_op(origin, server_home):
    import fcntl
    lock = server_home / "platform-data" / "update.lock"
    with open(lock, "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 0 and "another update is running" in _log(server_home)
    assert not (server_home / "platform-base").exists()


def test_free_flock_file_left_by_an_old_run_is_fine(origin, server_home):
    (server_home / "platform-data" / "update.lock").write_text("")
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 0, _out(proc)


def test_mkdir_lock_with_live_pid_is_busy(origin, server_home):
    lock = server_home / "platform-data" / "update.lock.d"
    lock.mkdir()
    (lock / "pid").write_text(f"{os.getpid()}\n")  # this pytest process is alive
    proc = _run(server_home, origin.url, origin.second, PLATFORM_TEST_NO_FLOCK="1")
    assert proc.returncode == 0 and "another update is running" in _log(server_home)
    assert not (server_home / "platform-base").exists()
    assert lock.exists()  # someone else's lock is left alone


def test_mkdir_lock_with_empty_pid_is_busy(origin, server_home):
    lock = server_home / "platform-data" / "update.lock.d"
    lock.mkdir()
    (lock / "pid").write_text("")
    proc = _run(server_home, origin.url, origin.second, PLATFORM_TEST_NO_FLOCK="1")
    assert proc.returncode == 0 and "pid starting" in _log(server_home)
    assert not (server_home / "platform-base").exists() and lock.exists()


def test_mkdir_lock_with_dead_pid_is_cleared(origin, server_home):
    lock = server_home / "platform-data" / "update.lock.d"
    lock.mkdir()
    dead = subprocess.Popen(["true"])
    dead.wait()
    (lock / "pid").write_text(f"{dead.pid}\n")
    proc = _run(server_home, origin.url, origin.second, PLATFORM_TEST_NO_FLOCK="1")
    assert proc.returncode == 0, _out(proc)
    assert not lock.exists()
    assert not list((server_home / "platform-data").glob("update.lock.d.stale.*"))  # moved aside, then removed
    assert os.readlink(server_home / "platform-base").endswith(origin.second)


def test_mkdir_stale_lock_taken_over_meanwhile_is_given_back(origin, server_home):
    """Two runs see the same dead pid; if the lock changed hands before this run moved it aside,
    the moved dir holds another pid, so it is given back and this run stands down. The pid file is
    a FIFO so the test decides exactly what each read sees: first the dead pid, then a live one."""
    import threading
    lock = server_home / "platform-data" / "update.lock.d"
    lock.mkdir()
    fifo = lock / "pid"
    os.mkfifo(fifo)
    dead = subprocess.Popen(["true"])
    dead.wait()
    stale = server_home / "platform-data"

    fed = []

    def feed():
        import time
        with open(fifo, "w") as fh:  # the first read: the dead run's pid
            fh.write(f"{dead.pid}\n")
        fed.append("dead")
        for _ in range(600):  # the second read is of the moved-aside dir
            moved = list(stale.glob("update.lock.d.stale.*"))
            if moved:
                with open(moved[0] / "pid", "w") as fh:
                    fh.write(f"{os.getpid()}\n")  # a live pid: the lock changed hands
                fed.append("live")
                return
            time.sleep(0.05)

    t = threading.Thread(target=feed, daemon=True)
    t.start()
    proc = _run(server_home, origin.url, origin.second, PLATFORM_TEST_NO_FLOCK="1")
    t.join(timeout=30)
    assert proc.returncode == 0, _out(proc)
    assert fed == ["dead", "live"]  # it moved the lock aside and re-read it, so the give-back ran
    assert "lock just changed hands" in _log(server_home)
    assert lock.is_dir() and (lock / "pid").exists()  # given back, with its FIFO
    assert not list(stale.glob("update.lock.d.stale.*"))
    assert not (server_home / "platform-base").exists()  # stood down, no deploy


def _proc_start_sh(pid):
    script = Path(__file__).resolve().parents[1] / "deploy" / "dreamhost" / "update.sh"
    body = script.read_text()
    fn = body[body.index("proc_start() {"):]
    fn = fn[:fn.index("\n}\n") + 3]
    return subprocess.run(["bash", "-c", fn + f'proc_start {pid}'], capture_output=True,
                          text=True, check=True).stdout


def test_proc_start_parses_after_the_last_paren_even_when_comm_has_one(tmp_path):
    """comm can hold ") " (any executable name), so field 22 is read after the LAST ") "."""
    import shutil
    odd = tmp_path / "a) b c"
    shutil.copy("/bin/sleep", odd)
    proc = subprocess.Popen([str(odd), "30"])
    try:
        import time
        time.sleep(0.2)
        stat = open(f"/proc/{proc.pid}/stat").read()
        assert ") b c) " in stat  # the comm really holds the paren
        assert _proc_start_sh(proc.pid) == "boot:" + stat.rsplit(") ", 1)[1].split()[19]
    finally:
        proc.kill()
        proc.wait()


def test_backup_then_migrate_then_swap(origin, server_home):
    data = server_home / "platform-data"
    _live_site(origin, server_home)
    env_file = data / "platform.env"
    _fake_venv(server_home)
    _pin(server_home, origin.second)  # cron run with the approved pin
    proc = _run(server_home, origin.url)
    assert proc.returncode == 0, _out(proc)
    backups = _backups(server_home)
    assert len(backups) == 1 and origin.second[:12] in backups[0].name
    assert oct(backups[0].stat().st_mode & 0o777) == "0o600"
    assert sqlite3.connect(backups[0]).execute("select v from t").fetchone() == ("kept",)
    lines = _calls(server_home)
    new = str(server_home / "releases" / origin.second)
    old = str(server_home / "releases" / origin.first)
    assert lines[0].startswith("pip install -q -r requirements.txt") and f"cwd={new}" in lines[0]
    assert "--require-hashes -r deploy/dreamhost/requirements-dreamhost.txt" in lines[1]
    assert lines[2].startswith("flask --app wsgi db upgrade") and f"env={env_file}" in lines[2]
    assert f"link={old}" in lines[2]  # migrations ran before the swap
    assert os.readlink(server_home / "platform-base") == new
    log = _log(server_home)
    assert log.index("backed up") < log.index("switched to " + origin.second)


def test_success_is_quiet_for_cron(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home)
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 0, _out(proc)
    assert proc.stdout == "" and proc.stderr == ""
    assert "switched to " + origin.second in _log(server_home)


def test_refusal_goes_to_stderr(origin, server_home):
    proc = _run(server_home, origin.url, "abc")
    assert proc.returncode == 1 and proc.stdout == ""
    assert proc.stderr.startswith("update.sh: REFUSED: ")


def test_same_sha_run_makes_no_backup_and_leaves_fcgi_alone(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home)
    _pin(server_home, origin.second)
    assert _run(server_home, origin.url).returncode == 0
    fcgi = server_home / "platform.sourflour.org" / "dispatch.fcgi"
    os.utime(fcgi, (1_000_000_000, 1_000_000_000))
    backups, calls = _backups(server_home), _calls(server_home)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 0 and "already at " + origin.second in _log(server_home)
    assert _backups(server_home) == backups and _calls(server_home) == calls
    assert os.stat(fcgi).st_mtime == 1_000_000_000


def test_global_credential_store_is_never_used(origin, server_home, tmp_path):
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text("[credential]\n\thelper = store\n")
    proc = _run(server_home, origin.url, origin.second, GIT_CONFIG_GLOBAL=str(gitconfig))
    assert proc.returncode == 0, _out(proc)
    assert any("git-upload-pack" in s for s in origin.seen)
    assert not (server_home / ".git-credentials").exists()
    assert not (server_home / ".config" / "git" / "credentials").exists()
    for path in server_home.rglob("*"):
        if path.is_file() and path.stat().st_size < 1_000_000:
            assert TOKEN.encode() not in path.read_bytes() or path.name == "github-token", path


def test_first_install_is_keyed_on_no_live_link(origin, server_home):
    _settings_file(server_home)  # settings already there, but nothing is live yet
    proc = _run(server_home, origin.url, origin.first)
    assert proc.returncode == 0, _out(proc)
    assert "first install" in _log(server_home) and _calls(server_home) == []


def test_missing_settings_refuses_once_a_release_is_live(origin, server_home):
    assert _run(server_home, origin.url, origin.first).returncode == 0
    env_file = server_home / "platform-data" / "platform.env"
    env_file.write_text(f"PLATFORM_REPO_URL={origin.url}\n")
    _fake_venv(server_home)
    proc = _run(server_home, origin.url, origin.second, PLATFORM_ENV_FILE=str(server_home / "nope.env"),
                _write_url=False)
    assert proc.returncode == 1 and "nope.env is missing" in proc.stderr
    assert os.readlink(server_home / "platform-base").endswith(origin.first)
    assert not (server_home / "platform-data" / "update.failed").exists()


def test_missing_settings_file_refuses_and_changes_nothing(origin, server_home):
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, _write_url=False)
    assert proc.returncode == 1
    assert "REFUSED: settings file" in proc.stderr and "is missing" in proc.stderr
    _nothing_changed(server_home, origin)


def test_missing_repo_url_refuses_and_changes_nothing(origin, server_home):
    _settings_file(server_home)
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, _write_url=False)
    assert proc.returncode == 1
    assert "REFUSED: PLATFORM_REPO_URL is not set in" in proc.stderr
    assert "docs/deploy-dreamhost.md" in proc.stderr
    _nothing_changed(server_home, origin)


def test_repo_url_in_platform_env_works(origin, server_home):
    (server_home / "platform-data" / "platform.env").write_text(
        f'SECRET_KEY=x\nexport PLATFORM_REPO_URL="{origin.url}"\n')
    (server_home / "platform-data" / "platform.env").chmod(0o600)
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, _write_url=False)
    assert proc.returncode == 0, _out(proc)
    assert os.readlink(server_home / "platform-base").endswith(origin.second)


def test_repo_url_from_the_environment_is_ignored(origin, server_home):
    _settings_file(server_home)
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, _write_url=False, PLATFORM_REPO_URL=origin.url)
    assert proc.returncode == 1 and "PLATFORM_REPO_URL is not set" in proc.stderr
    _nothing_changed(server_home, origin)


@pytest.mark.parametrize("mode", [0o620, 0o640, 0o644, 0o604, 0o400, 0o700], ids=oct)
def test_settings_file_must_be_exactly_mode_600(origin, server_home, mode):
    _set_repo_url(server_home, origin.url)
    (server_home / "platform-data" / "platform.env").chmod(mode)
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, _write_url=False)
    assert proc.returncode == 1 and "must be mode 600" in proc.stderr
    _nothing_changed(server_home, origin)


def test_symlinked_settings_file_has_its_own_message(origin, server_home, tmp_path):
    real = tmp_path / "real.env"
    real.write_text(f"PLATFORM_REPO_URL={origin.url}\n")
    real.chmod(0o600)
    (server_home / "platform-data" / "platform.env").symlink_to(real)
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, _write_url=False)
    assert proc.returncode == 1 and "platform.env is a symlink" in proc.stderr
    _nothing_changed(server_home, origin)


def test_settings_file_owned_by_someone_else_refuses(origin, server_home, tmp_path):
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    real_stat = shutil.which("stat")
    target = server_home / "platform-data" / "platform.env"
    _set_repo_url(server_home, origin.url)
    (fakebin / "stat").write_text(
        f'#!/bin/sh\nif [ "$1" = "-c" ] && [ "$2" = "%u" ] && [ "$3" = "{target}" ]; then echo 99999; exit 0; fi\n'
        f'exec {real_stat} "$@"\n')
    (fakebin / "stat").chmod(0o755)
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, _write_url=False, PATH=f"{fakebin}:{os.environ['PATH']}")
    assert proc.returncode == 1
    assert "settings file" in proc.stderr and "not owned by this user" in proc.stderr
    _nothing_changed(server_home, origin)


def test_missing_venv_refuses_once_a_release_is_live(origin, server_home):
    assert _run(server_home, origin.url, origin.first).returncode == 0
    _settings_file(server_home)
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 1 and "is missing pip or flask" in proc.stderr
    assert os.readlink(server_home / "platform-base").endswith(origin.first)


# Failed-state latch.

def test_failed_migration_latches_and_leaves_live_release_alone(origin, server_home):
    data = server_home / "platform-data"
    _live_site(origin, server_home)
    _fake_venv(server_home, fail="flask")
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 1 and "db upgrade failed" in proc.stderr
    assert "FAILED at step migrate" in proc.stderr
    assert os.readlink(server_home / "platform-base").endswith(origin.first)
    latch = data / "update.failed"
    assert oct(latch.stat().st_mode & 0o777) == "0o600"
    text = latch.read_text()
    assert f"sha={origin.second}" in text and "step=migrate" in text and "time=20" in text
    assert not (data / "update.lock.d").exists()


def test_latch_refuses_every_later_run_until_deleted(origin, server_home):
    data = server_home / "platform-data"
    _live_site(origin, server_home)
    _fake_venv(server_home, fail="flask")
    assert _run(server_home, origin.url, origin.second).returncode == 1
    _fake_venv(server_home)  # the problem is fixed, but the latch still holds
    backups, calls = _backups(server_home), _calls(server_home)
    origin.seen.clear()
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 1
    assert "REFUSED: an earlier run failed" in proc.stderr and "update.failed" in proc.stderr
    assert _backups(server_home) == backups and _calls(server_home) == calls
    assert origin.seen == []
    assert os.readlink(server_home / "platform-base").endswith(origin.first)
    (data / "update.failed").unlink()  # Danny looked and cleared it
    proc = _run(server_home, origin.url)
    assert proc.returncode == 0, _out(proc)
    assert os.readlink(server_home / "platform-base").endswith(origin.second)
    assert len(_backups(server_home)) == len(backups) + 1


def test_failed_pip_latches(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home, fail="pip")
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 1 and "pip install failed" in proc.stderr
    assert "step=pip" in (server_home / "platform-data" / "update.failed").read_text()
    assert not any(c.startswith("flask") for c in _calls(server_home))


def test_failed_swap_latches(origin, server_home):
    _settings_file(server_home)
    _make_db(server_home)
    _fake_venv(server_home)
    live = server_home / "platform-base"
    live.mkdir()  # a real folder where the link should be: mv -T cannot replace it
    (live / "keep.txt").write_text("x")
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 1
    assert "step=swap" in (server_home / "platform-data" / "update.failed").read_text()
    assert (live / "keep.txt").exists() and not live.is_symlink()


def test_refusals_before_any_change_do_not_latch(origin, server_home):
    (server_home / "platform-data" / "github-token").write_text("wrong-token-value-xyz\n")
    assert _run(server_home, origin.url, origin.second).returncode == 1  # fetch fails (auth)
    assert _run(server_home, origin.url, "1" * 40).returncode == 1
    assert not (server_home / "platform-data" / "update.failed").exists()


# Rollback.

def _site_on_second(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home)
    assert _run(server_home, origin.url, origin.second).returncode == 0
    assert os.readlink(server_home / "platform-base").endswith(origin.second)
    _set_rev(server_home, NEW_REV)  # what the real db upgrade would have done


def test_normal_run_to_an_older_revision_fails_safely(origin, server_home):
    """Old code cannot migrate a newer database ("Can't locate revision"): refuse, latch, keep live."""
    _site_on_second(origin, server_home)
    _fake_venv(server_home, fail_in=origin.first)
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 1 and "db upgrade failed" in proc.stderr
    assert "Can't locate revision" in _log(server_home)
    assert os.readlink(server_home / "platform-base").endswith(origin.second)
    assert "step=migrate" in (server_home / "platform-data" / "update.failed").read_text()


def test_rollback_refused_while_db_is_at_a_revision_only_the_newer_release_has(origin, server_home):
    _site_on_second(origin, server_home)
    fcgi = server_home / "platform.sourflour.org" / "dispatch.fcgi"
    mtime = os.stat(fcgi).st_mtime
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first)  # no restore done
    assert proc.returncode == 1
    assert "REFUSED: rollback refused: the database is at revision 0037_next" in proc.stderr
    assert os.readlink(server_home / "platform-base").endswith(origin.second)
    assert not (server_home / "platform-data" / "update.failed").exists()
    assert _db_rev(server_home) == NEW_REV and os.stat(fcgi).st_mtime == mtime


def test_rollback_refused_with_no_version_table(origin, server_home):
    _site_on_second(origin, server_home)
    con = sqlite3.connect(server_home / "platform-data" / "platform.db")
    con.execute("drop table alembic_version")
    con.commit()
    con.close()
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first)
    assert proc.returncode == 1 and "has no alembic_version table" in proc.stderr
    assert os.readlink(server_home / "platform-base").endswith(origin.second)
    assert not (server_home / "platform-data" / "update.failed").exists()


def test_rollback_refused_with_no_database_and_creates_none(origin, server_home):
    _site_on_second(origin, server_home)
    db = server_home / "platform-data" / "platform.db"
    db.unlink()
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first)
    assert proc.returncode == 1 and "has no alembic_version table" in proc.stderr
    assert not db.exists()  # opened read only, never created


def test_rollback_switches_without_pip_or_migrate_after_restore(origin, server_home):
    _site_on_second(origin, server_home)
    fcgi = server_home / "platform.sourflour.org" / "dispatch.fcgi"
    fcgi.rename(fcgi.with_name("dispatch.fcgi.off"))  # site down, as the doc says
    backup = _backups(server_home)[-1]  # taken before the newer release, at the old revision
    shutil.copy(backup, server_home / "platform-data" / "platform.db")  # restore
    assert _db_rev(server_home) == OLD_REV
    backups, calls = _backups(server_home), _calls(server_home)
    origin.seen.clear()
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first)
    assert proc.returncode == 0, _out(proc)
    assert os.readlink(server_home / "platform-base") == str(server_home / "releases" / origin.first)
    assert _calls(server_home) == calls and _backups(server_home) == backups
    assert origin.seen == []  # no fetch, no token use
    log = _log(server_home)
    assert "rollback check: database revision 0036_base" in log
    assert "rolled back to " + origin.first in log
    assert not fcgi.exists()  # the script never brings the site back up by itself
    proc = _run(server_home, origin.url)  # the next cron run stays on the pinned SHA
    assert proc.returncode == 0 and "already at " + origin.first in _log(server_home)


def test_rollback_reads_database_url_from_the_settings_file(origin, server_home, tmp_path):
    _site_on_second(origin, server_home)  # default platform.db stays at the newer revision
    other = tmp_path / "elsewhere.db"
    _make_db(server_home, OLD_REV, path=other)
    (server_home / "platform-data" / "platform.env").write_text(
        f"SECRET_KEY=x\nDATABASE_URL=sqlite:///{other}\n")
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first)
    assert proc.returncode == 0, _out(proc)
    assert os.readlink(server_home / "platform-base").endswith(origin.first)


def test_rollback_refuses_an_unknown_database_scheme(origin, server_home):
    _site_on_second(origin, server_home)
    (server_home / "platform-data" / "platform.env").write_text("SECRET_KEY=x\nDATABASE_URL=mysql://h/db\n")
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first)
    assert proc.returncode == 1 and "malformed or not sqlite or postgres" in proc.stderr
    assert not (server_home / "platform-data" / "update.failed").exists()


def test_rollback_without_sha_argument_uses_the_pin(origin, server_home):
    _site_on_second(origin, server_home)
    _set_rev(server_home, OLD_REV)  # backup restored
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback")
    assert proc.returncode == 0, _out(proc)
    assert os.readlink(server_home / "platform-base").endswith(origin.first)


def test_rollback_needs_the_sha_pinned_first(origin, server_home):
    _site_on_second(origin, server_home)
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, "--rollback", origin.first)
    assert proc.returncode == 1 and "needs that SHA in" in proc.stderr
    assert os.readlink(server_home / "platform-base").endswith(origin.second)


def test_rollback_refuses_a_release_not_on_the_server(origin, server_home):
    assert _run(server_home, origin.url, origin.second).returncode == 0
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first)
    assert proc.returncode == 1 and "is not a complete release already on this server" in proc.stderr
    assert os.readlink(server_home / "platform-base").endswith(origin.second)


def test_rollback_refuses_a_release_off_main(origin, server_home):
    assert _run(server_home, origin.url, origin.second).returncode == 0
    fake = server_home / "releases" / origin.side
    fake.mkdir()
    (fake / ".release-sha").write_text(origin.side + "\n")
    cache = server_home / ".platform-base-cache.git"
    subprocess.run(["git", "-C", str(cache), "fetch", "-q", str(origin.bare), "side:refs/heads/side"],
                   check=True)
    _pin(server_home, origin.side)
    proc = _run(server_home, origin.url, "--rollback", origin.side)
    assert proc.returncode == 1 and "is not on main" in proc.stderr
    assert os.readlink(server_home / "platform-base").endswith(origin.second)


def test_rollback_is_refused_while_latched(origin, server_home):
    _site_on_second(origin, server_home)
    (server_home / "platform-data" / "update.failed").write_text("sha=x time=y step=migrate\n")
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first)
    assert proc.returncode == 1 and "an earlier run failed" in proc.stderr


@pytest.mark.parametrize("args", [["--force"], ["--rollback", "a" * 40, "extra"]])
def test_unknown_options_refuse(origin, server_home, args):
    proc = _run(server_home, origin.url, *args)
    assert proc.returncode == 1 and "REFUSED" in proc.stderr


def test_script_is_executable_and_has_no_long_dashes():
    assert os.access(SCRIPT, os.X_OK)
    text = SCRIPT.read_text()
    assert "\u2013" not in text and "\u2014" not in text
    assert "set -eu" in text and "umask 077" in text
    assert "mv -T" in text  # atomic symlink swap, never ln -sfn on the live link
    assert "set -o pipefail" in text
    assert "remote main" not in text  # no fallback to main
    # test-change (ab0-follow-main, Danny's decision Dec 23, 2026): the tip of main is deployed only
    # inside the follow-main branch, which only the exact pin "follow-main" turns on.
    assert text.count('WANT="$MAIN_SHA"') == 1 and text.count("FOLLOW=1") == 1
    follow = text[text.index('if [ "$FOLLOW" = "1" ]; then'):]
    assert follow.index('WANT="$MAIN_SHA"') < follow.index("\nfi\n")
    assert 'if [ "$#" -eq 0 ] && [ "$PIN" = "follow-main" ]; then' in text
    assert 'TOKEN_FILE="${PLATFORM_TOKEN_FILE:-$DATA_DIR/github-token}"' in text
    assert "PLATFORM_REPO_URL:-" not in text  # no default releases repo
    assert "github.com/" not in text


# The latch is on disk while a step runs, so a killed run is caught too.

def _wait_for_pip(home, proc, timeout=30, step="pip"):
    import time
    latch = home / "platform-data" / "update.failed"
    pid_file = home / f"{step}.pid"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pid_file.exists() and pid_file.read_text().strip() and latch.exists() \
                and f"step={step}" in latch.read_text():
            return int(pid_file.read_text())
        assert proc.poll() is None, proc.communicate()
        time.sleep(0.05)
    raise AssertionError(f"update.sh never reached the {step} step")


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A zombie still answers kill 0; check its state.
    stat = Path(f"/proc/{pid}/stat")
    return stat.exists() and stat.read_text().split()[2] != "Z"


def _gone_soon(pid, timeout=10):
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return False


def test_latch_is_in_progress_while_a_step_runs_and_sigterm_keeps_it(origin, server_home):
    import signal
    _live_site(origin, server_home)
    _fake_venv(server_home, slow_pip=True)
    proc = _start(server_home, origin.url, origin.second)
    pip_pid = None
    try:
        pip_pid = _wait_for_pip(server_home, proc)
        latch = server_home / "platform-data" / "update.failed"
        text = latch.read_text()
        assert f"sha={origin.second}" in text and "step=pip in-progress" in text and "time=20" in text
        assert oct(latch.stat().st_mode & 0o777) == "0o600"
        proc.send_signal(signal.SIGTERM)
        out, err = proc.communicate(timeout=20)
        assert proc.returncode == 1
        assert "FAILED at step pip" in err
        assert "step=pip failed" in latch.read_text()
        assert _gone_soon(pip_pid)  # the trap stopped our own pip
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if pip_pid and _alive(pip_pid):
            os.kill(pip_pid, 9)
    assert os.readlink(server_home / "platform-base").endswith(origin.first)
    _fake_venv(server_home)
    proc2 = _run(server_home, origin.url, origin.second)
    assert proc2.returncode == 1 and "REFUSED: an earlier run failed" in proc2.stderr


def test_sigkill_during_pip_leaves_the_latch(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home, slow_pip=True)
    proc = _start(server_home, origin.url, origin.second)
    pip_pid = None
    try:
        pip_pid = _wait_for_pip(server_home, proc)
        proc.kill()  # SIGKILL: no trap runs
        proc.communicate(timeout=20)
        latch = server_home / "platform-data" / "update.failed"
        assert "step=pip in-progress" in latch.read_text()
        # The orphaned pip is still running, but it never inherited the lock fd, so the next run
        # gets the lock and refuses on the latch instead of saying another update is running.
        assert _alive(pip_pid)
        _fake_venv(server_home)
        proc2 = _run(server_home, origin.url, origin.second)
        assert proc2.returncode == 1 and "REFUSED: an earlier run failed" in proc2.stderr
        assert "step=pip in-progress" in proc2.stderr
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if pip_pid and _alive(pip_pid):
            os.kill(pip_pid, 9)  # the fake pip this test started
    assert os.readlink(server_home / "platform-base").endswith(origin.first)


def test_success_removes_the_latch(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home)
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 0, _out(proc)
    assert not (server_home / "platform-data" / "update.failed").exists()
    assert not (server_home / "platform-data" / "update.failed.tmp").exists()


def test_same_sha_no_op_never_writes_a_latch(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home)
    assert _run(server_home, origin.url, origin.second).returncode == 0
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 0 and not (server_home / "platform-data" / "update.failed").exists()


def test_busy_run_does_not_see_the_in_progress_latch_as_failure(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home, slow_pip=True)
    proc = _start(server_home, origin.url, origin.second)
    pip_pid = None
    try:
        pip_pid = _wait_for_pip(server_home, proc)
        proc2 = _run(server_home, origin.url, origin.second)  # cron fires during the deploy
        assert proc2.returncode == 0 and proc2.stderr == ""
        assert "another update is running" in _log(server_home)
    finally:
        proc.kill()
        proc.wait()
        if pip_pid and _alive(pip_pid):
            os.kill(pip_pid, 9)


# Rollback check details.

def test_rollback_refused_when_db_is_not_at_the_target_head(origin, server_home):
    """0036 in the database, target release has 0037 on top of it: not its head."""
    _site_on_second(origin, server_home)
    _set_rev(server_home, OLD_REV)
    _pin(server_home, origin.first)
    assert _run(server_home, origin.url, "--rollback", origin.first).returncode == 0
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, "--rollback", origin.second)
    assert proc.returncode == 1
    assert "newer migrations on top of it" in proc.stderr and "0036_base" in proc.stderr
    assert os.readlink(server_home / "platform-base").endswith(origin.first)
    assert not (server_home / "platform-data" / "update.failed").exists()


def test_rollback_revision_grep_is_anchored(origin, server_home):
    _site_on_second(origin, server_home)
    _set_rev(server_home, DECOY_REV)  # only appears as "x_revision = '...'" in the old release
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first)
    assert proc.returncode == 1 and f"revision {DECOY_REV}, which release" in proc.stderr
    assert os.readlink(server_home / "platform-base").endswith(origin.second)


def test_rollback_swap_failure_arms_the_latch(origin, server_home):
    _site_on_second(origin, server_home)
    _set_rev(server_home, OLD_REV)
    live = server_home / "platform-base"
    live.unlink()
    live.mkdir()  # a real folder where the link should be: mv -T cannot replace it
    (live / "keep.txt").write_text("x")
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first)
    assert proc.returncode == 1 and "FAILED at step swap" in proc.stderr
    assert "step=swap" in (server_home / "platform-data" / "update.failed").read_text()


def test_rollback_check_is_read_only(origin, server_home):
    import hashlib
    _site_on_second(origin, server_home)
    _set_rev(server_home, OLD_REV)
    db = server_home / "platform-data" / "platform.db"
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first)
    assert proc.returncode == 0, _out(proc)
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before
    con = sqlite3.connect(db)
    tables = {r[0] for r in con.execute("select name from sqlite_master")}
    con.close()
    assert "update_sh_write_probe" not in tables
    assert not Path(str(db) + "-journal").exists()


def test_db_check_refuses_if_the_database_opened_writable(origin, server_home, tmp_path):
    """The in-script write probe: a python whose sqlite ignores mode=ro must be caught."""
    _site_on_second(origin, server_home)
    _set_rev(server_home, OLD_REV)
    shim = tmp_path / "rw_shim"
    shim.mkdir()
    (shim / "sitecustomize.py").write_text(
        "import sqlite3\n_c = sqlite3.connect\n"
        "def connect(db, *a, **k):\n"
        "    return _c(db.replace('mode=ro', 'mode=rw') if isinstance(db, str) else db, *a, **k)\n"
        "sqlite3.connect = connect\n")
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first, PYTHONPATH=str(shim))
    assert proc.returncode == 1 and "writable during the read only check" in proc.stderr
    assert os.readlink(server_home / "platform-base").endswith(origin.second)


# One database resolver for the backup and the rollback check.

@pytest.mark.parametrize("line", [
    'export DATABASE_URL="sqlite:///{path}"',
    "DATABASE_URL = 'sqlite:///{path}'",
    "  DATABASE_URL=sqlite:///{path}  ",
])
def test_database_url_forms_are_parsed(origin, server_home, tmp_path, line):
    _site_on_second(origin, server_home)  # platform.db stays at the newer revision
    other = tmp_path / "other.db"
    _make_db(server_home, OLD_REV, path=other)
    (server_home / "platform-data" / "platform.env").write_text(
        "SECRET_KEY=x\n" + line.format(path=other) + "\n")
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first)
    assert proc.returncode == 0, _out(proc)


@pytest.mark.parametrize("value, problem", [
    ("", "is empty"),
    ("sqlite:///relative.db", "needs an absolute path"),
    ("sqlite://", "needs an absolute path"),
    ("mysql://h/db", "malformed or not sqlite or postgres"),
])
def test_bad_database_url_refuses_before_any_change(origin, server_home, value, problem):
    _site_on_second(origin, server_home)
    (server_home / "platform-data" / "platform.env").write_text(f"SECRET_KEY=x\nDATABASE_URL={value}\n")
    backups = _backups(server_home)
    third = origin.push_main("app.txt", "v3\n")
    proc = _run(server_home, origin.url, third)
    assert proc.returncode == 1 and problem in proc.stderr
    assert _backups(server_home) == backups
    assert not (server_home / "platform-data" / "update.failed").exists()


def test_inherited_database_url_is_ignored(origin, server_home, tmp_path):
    _site_on_second(origin, server_home)  # platform.db at the newer revision, no DATABASE_URL line
    other = tmp_path / "other.db"
    _make_db(server_home, OLD_REV, path=other)
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first, DATABASE_URL=f"sqlite:///{other}")
    assert proc.returncode == 1 and "the database is at revision 0037_next" in proc.stderr


def test_backup_uses_the_same_database_as_the_settings(origin, server_home, tmp_path):
    _live_site(origin, server_home)
    other = tmp_path / "settings.db"
    _make_db(server_home, OLD_REV, path=other)
    con = sqlite3.connect(other)
    con.execute("insert into t values ('from settings')")
    con.commit()
    con.close()
    (server_home / "platform-data" / "platform.env").write_text(f"SECRET_KEY=x\nDATABASE_URL=sqlite:///{other}\n")
    _fake_venv(server_home)
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 0, _out(proc)
    (backup,) = _backups(server_home)
    rows = {r[0] for r in sqlite3.connect(backup).execute("select v from t")}
    assert "from settings" in rows
    assert f"backed up {other}" in _log(server_home)


def test_db_file_override_that_disagrees_with_settings_refuses(origin, server_home, tmp_path):
    _live_site(origin, server_home)
    other = tmp_path / "settings.db"
    _make_db(server_home, OLD_REV, path=other)
    (server_home / "platform-data" / "platform.env").write_text(f"SECRET_KEY=x\nDATABASE_URL=sqlite:///{other}\n")
    _fake_venv(server_home)
    proc = _run(server_home, origin.url, origin.second,
                PLATFORM_DB_FILE=str(server_home / "platform-data" / "platform.db"))
    assert proc.returncode == 1 and "disagree" in proc.stderr
    assert _backups(server_home) == [] and not (server_home / "platform-data" / "update.failed").exists()


def test_postgres_connection_failure_has_its_own_message(origin, server_home):
    pytest.importorskip("sqlalchemy")
    pytest.importorskip("psycopg")
    _site_on_second(origin, server_home)
    (server_home / "platform-data" / "platform.env").write_text(
        "SECRET_KEY=x\nDATABASE_URL=postgresql+psycopg://nobody:not-the-password@127.0.0.1:1/x\n")
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first)
    assert proc.returncode == 1
    assert "could not connect to or log into the Postgres database" in proc.stderr
    assert "no alembic_version table" not in proc.stderr
    assert "not-the-password" not in proc.stderr + _log(server_home)
    assert not (server_home / "platform-data" / "update.failed").exists()


# pipefail, behaviorally: a failing left side of a pipeline must stop the script.

def test_failed_git_archive_in_a_pipeline_refuses(origin, server_home, tmp_path):
    fakebin = tmp_path / "fakegit"
    fakebin.mkdir()
    real_git = shutil.which("git")
    (fakebin / "git").write_text(
        '#!/bin/sh\n'
        'if [ "$1" = "-C" ] && [ "$3" = "archive" ]; then tar -cf - -T /dev/null; exit 1; fi\n'
        f'exec {real_git} "$@"\n')
    (fakebin / "git").chmod(0o755)
    proc = _run(server_home, origin.url, origin.second, PATH=f"{fakebin}:{os.environ['PATH']}")
    assert proc.returncode == 1 and "could not unpack" in proc.stderr
    assert not (server_home / "releases" / origin.second).exists()
    assert not (server_home / "platform-base").exists()
    assert not list((server_home / "releases").glob(".tmp-*"))


# Settings are read with python-dotenv, exactly as the app reads them (Reviewer Medium on 4316ee6).

def _write_settings(home, *lines):
    env_file = home / "platform-data" / "platform.env"
    env_file.write_text("SECRET_KEY=x\n" + "".join(ln + "\n" for ln in lines))
    env_file.chmod(0o600)


def test_inline_comment_and_home_in_database_url_still_back_up_before_migrate(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home)
    _write_settings(server_home,
                    "DATABASE_URL=sqlite:///${HOME}/platform-data/platform.db  # the live database")
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 0, _out(proc)
    (backup,) = _backups(server_home)
    assert sqlite3.connect(backup).execute("select v from t").fetchone() == ("kept",)
    db = server_home / "platform-data" / "platform.db"
    log = _log(server_home)
    assert f"backed up {db} to {backup}" in log
    assert any(c.startswith("flask --app wsgi db upgrade") for c in _calls(server_home))
    assert log.index("backed up") < log.index("switched to " + origin.second)


def test_database_url_naming_a_missing_file_refuses_before_migrate(origin, server_home):
    """The old shell parser kept '# comment' in the path, skipped the backup and still migrated."""
    _live_site(origin, server_home)
    _fake_venv(server_home)
    _write_settings(server_home, "DATABASE_URL=sqlite:///${HOME}/platform-data/gone.db # moved")
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url)
    assert proc.returncode == 1
    assert "gone.db" in proc.stderr and "refusing to migrate" in proc.stderr
    assert _calls(server_home) == [] and _backups(server_home) == []
    assert not (server_home / "platform-data" / "update.failed").exists()
    assert os.readlink(server_home / "platform-base").endswith(origin.first)


def test_live_site_needs_a_database_url_line(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home)
    _write_settings(server_home)
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 1 and "DATABASE_URL is not set in" in proc.stderr
    assert _calls(server_home) == [] and _backups(server_home) == []
    assert not (server_home / "platform-data" / "update.failed").exists()


def test_live_site_needs_dotenv_in_the_venv(origin, server_home, tmp_path):
    _live_site(origin, server_home)
    _fake_venv(server_home)
    shim = tmp_path / "no_dotenv"
    (shim / "dotenv").mkdir(parents=True)
    (shim / "dotenv" / "__init__.py").write_text("raise ImportError('hidden for the test')\n")
    proc = _run(server_home, origin.url, origin.second, PYTHONPATH=str(shim))
    assert proc.returncode == 1 and "cannot import python-dotenv" in proc.stderr
    assert _calls(server_home) == [] and _backups(server_home) == []


def test_repo_url_with_an_inline_comment_is_read_like_the_app(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home)
    _write_settings(server_home, _db_line(server_home).strip(),
                    f"PLATFORM_REPO_URL={origin.url}   # releases repo")
    proc = _run(server_home, origin.url, origin.second, _write_url=False)
    assert proc.returncode == 0, _out(proc)
    assert os.readlink(server_home / "platform-base").endswith(origin.second)


def test_before_the_venv_exists_an_inline_comment_is_refused_not_misread(origin, server_home):
    _write_settings(server_home, f"PLATFORM_REPO_URL={origin.url} # releases repo")
    _pin(server_home, origin.second)
    proc = _run(server_home, origin.url, _write_url=False)
    assert proc.returncode == 1 and "is not a plain PLATFORM_REPO_URL=value line" in proc.stderr
    _nothing_changed(server_home, origin)


def test_postgres_scheme_is_refused_with_a_hint(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home)
    _write_settings(server_home, "DATABASE_URL=postgres://u:p@127.0.0.1:1/x")
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 1 and "write postgresql:// instead" in proc.stderr
    assert _calls(server_home) == []
    assert not (server_home / "platform-data" / "update.failed").exists()


def test_postgres_backup_notice_reaches_stderr(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home)
    _write_settings(server_home, "DATABASE_URL=postgresql+psycopg://u:p@127.0.0.1:1/x")
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 0, _out(proc)
    assert "take a pg_dump yourself" in proc.stderr and "take a pg_dump yourself" in _log(server_home)
    assert "u:p@" not in proc.stderr + _log(server_home)


# Postgres rollback check: the session must be READ ONLY (fake SQLAlchemy records every statement).

FAKE_SQLALCHEMY = """
import json, os
LOG = os.environ["FAKE_SA_LOG"]
def _rec(kind, value):
    with open(LOG, "a") as f:
        f.write(json.dumps([kind, value]) + "\\n")
def text(sql):
    return sql
class _Result:
    def __init__(self, rows):
        self.rows = rows
    def scalar(self):
        return self.rows[0][0]
    def fetchall(self):
        return self.rows
class _Conn:
    def execute(self, sql):
        _rec("sql", sql)
        if sql.startswith("SHOW transaction_read_only"):
            return _Result([(os.environ.get("FAKE_SA_READ_ONLY", "on"),)])
        return _Result([(os.environ["FAKE_SA_REV"],)])
    def close(self):
        _rec("close", "")
class _Engine:
    def connect(self):
        return _Conn()
def create_engine(url, connect_args=None):
    _rec("engine", connect_args)
    return _Engine()
"""
FAKE_SQLALCHEMY_EXC = "class SQLAlchemyError(Exception): pass\nclass ProgrammingError(SQLAlchemyError): pass\n"


def _fake_sqlalchemy(tmp_path):
    pkg = tmp_path / "fake_sa" / "sqlalchemy"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text(FAKE_SQLALCHEMY)
    (pkg / "exc.py").write_text(FAKE_SQLALCHEMY_EXC)
    return pkg.parent


@pytest.mark.parametrize("read_only", ["on", "off"])
def test_postgres_rollback_check_runs_read_only(origin, server_home, tmp_path, read_only):
    import json
    _site_on_second(origin, server_home)
    _write_settings(server_home, "DATABASE_URL=postgresql+psycopg://u:secret@db.invalid/x")
    record = tmp_path / "sa.log"
    _pin(server_home, origin.first)
    proc = _run(server_home, origin.url, "--rollback", origin.first,
                PYTHONPATH=str(_fake_sqlalchemy(tmp_path)), FAKE_SA_LOG=str(record),
                FAKE_SA_REV=OLD_REV, FAKE_SA_READ_ONLY=read_only)
    events = [json.loads(line) for line in record.read_text().splitlines()]
    assert events[0] == ["engine", {"connect_timeout": 10}]
    sqls = [v for k, v in events if k == "sql"]
    assert sqls[0] == "SET TRANSACTION READ ONLY"
    assert sqls[1] == "SHOW transaction_read_only"
    if read_only == "on":
        assert proc.returncode == 0, _out(proc)
        assert sqls[2] == "select version_num from alembic_version"
        assert os.readlink(server_home / "platform-base").endswith(origin.first)
    else:
        assert proc.returncode == 1 and "writable during the read only check" in proc.stderr
        assert len(sqls) == 2  # never read on a writable session
        assert os.readlink(server_home / "platform-base").endswith(origin.second)
    assert "secret" not in proc.stderr + _log(server_home)


# A run killed during the backup: the latch is already on disk.

@pytest.mark.parametrize("how", ["TERM", "KILL"])
def test_kill_during_backup_leaves_the_latch(origin, server_home, how):
    import signal
    _live_site(origin, server_home)
    _fake_venv(server_home, slow_backup=True)
    proc = _start(server_home, origin.url, origin.second)
    backup_pid = None
    try:
        backup_pid = _wait_for_pip(server_home, proc, step="backup")
        latch = server_home / "platform-data" / "update.failed"
        assert "step=backup in-progress" in latch.read_text()
        proc.send_signal(signal.SIGTERM if how == "TERM" else signal.SIGKILL)
        out, err = proc.communicate(timeout=20)
        assert proc.returncode != 0
        if how == "TERM":
            assert "FAILED at step backup" in err and "step=backup failed" in latch.read_text()
            assert _gone_soon(backup_pid)
        else:
            assert "step=backup in-progress" in latch.read_text()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if backup_pid and _alive(backup_pid):
            os.kill(backup_pid, 9)  # the fake backup this test started
    assert _calls(server_home) == []  # no pip, no migrate
    assert os.readlink(server_home / "platform-base").endswith(origin.first)
    (server_home / "venv-platform" / "bin" / "python").unlink()  # back to a quick backup
    _fake_venv(server_home)
    proc2 = _run(server_home, origin.url, origin.second)
    assert proc2.returncode == 1 and "REFUSED: an earlier run failed" in proc2.stderr


# TERM stops the child's whole process group (pip's build processes too), and only that group.

def test_sigterm_stops_the_whole_pip_process_group(origin, server_home):
    import signal
    _live_site(origin, server_home)
    _fake_venv(server_home, slow_pip="tree")
    proc = _start(server_home, origin.url, origin.second)
    pip_pid = grandchild = None
    try:
        pip_pid = _wait_for_pip(server_home, proc)
        grandchild = int((server_home / "pip.child").read_text())
        assert os.getpgid(pip_pid) == pip_pid  # pip leads its own group
        assert os.getpgid(grandchild) == pip_pid
        assert os.getpgid(proc.pid) != pip_pid  # update.sh is outside it
        proc.send_signal(signal.SIGTERM)
        out, err = proc.communicate(timeout=20)
        assert proc.returncode == 1 and "FAILED at step pip" in err
        assert _gone_soon(pip_pid) and _gone_soon(grandchild)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        for pid in (pip_pid, grandchild):
            if pid and _alive(pid):
                os.kill(pid, 9)  # processes this test started
    assert "step=pip failed" in (server_home / "platform-data" / "update.failed").read_text()


def test_sigterm_falls_back_to_the_child_when_it_does_not_lead_a_group(origin, server_home, tmp_path):
    """The pgid check: if setsid did not make the child a group leader, TERM goes to the child
    itself (a group signal to "-pid" would hit no group and leave pip running)."""
    import signal
    fake = tmp_path / "fake-setsid"
    fake.mkdir()
    (fake / "setsid").write_text('#!/bin/sh\nexec "$@"\n')  # no new session or group
    (fake / "setsid").chmod(0o755)
    _live_site(origin, server_home)
    _fake_venv(server_home, slow_pip=True)
    proc = _start(server_home, origin.url, origin.second,
                  PATH=f"{fake}{os.pathsep}{os.environ['PATH']}")
    pip_pid = None
    try:
        pip_pid = _wait_for_pip(server_home, proc)
        assert os.getpgid(pip_pid) != pip_pid  # not a group leader
        assert os.getpgid(pip_pid) == os.getpgid(proc.pid)
        proc.send_signal(signal.SIGTERM)
        out, err = proc.communicate(timeout=20)
        assert proc.returncode == 1 and "FAILED at step pip" in err
        assert _gone_soon(pip_pid)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if pip_pid and _alive(pip_pid):
            os.kill(pip_pid, 9)  # the fake pip this test started
    assert "step=pip failed" in (server_home / "platform-data" / "update.failed").read_text()


# The fetch runs in its own process group with the lock fd closed (Reviewer Lows on 6d5773a).

def _group_alive(pgid):
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _wait_for_fetch_group(home, proc, timeout=30):
    """The fetch's process group id, once update.sh has recorded it and the group is running."""
    import time
    rec = home / "platform-data" / "update.fetch"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        text = rec.read_text().split() if rec.exists() else []
        if text and text[0].isdigit() and len(text) > 1:
            pgid = int(text[0])
            if _group_alive(pgid) and os.getpgid(pgid) == pgid:
                time.sleep(0.5)  # let git connect and stall
                return pgid
        assert proc.poll() is None, proc.communicate()
        time.sleep(0.05)
    raise AssertionError("update.sh never started a recorded fetch group")


def _group_gone_soon(pgid, timeout=10):
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _group_alive(pgid):
            return True
        time.sleep(0.05)
    return False


def _flock_free(home):
    import fcntl
    path = home / "platform-data" / "update.lock"
    with open(path, "a") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        fcntl.flock(fh, fcntl.LOCK_UN)
    return True


LOCK_MODES = {"flock": {}, "mkdir": {"PLATFORM_TEST_NO_FLOCK": "1"}}


@pytest.mark.parametrize("lock", list(LOCK_MODES))
def test_sigkill_during_a_stalled_fetch_leaves_no_lock_and_the_next_run_stops_the_orphan(
        origin, server_home, stalled_port, lock):
    """SIGKILL cannot be trapped, so the fetch group lives on. It must not hold the lock, and the
    next run (either lock kind) must stop it before using the cache, then deploy correctly."""
    import signal
    _pin(server_home, origin.second)
    stalled = f"https://127.0.0.1:{stalled_port}/platform-base.git"
    proc = _start(server_home, stalled, PLATFORM_GIT_STALL_SECONDS="30",
                  PLATFORM_TEST_ALLOW_LOOPBACK_HTTP="", TZ="America/Los_Angeles",
                  **LOCK_MODES[lock])
    pgid = None
    try:
        pgid = _wait_for_fetch_group(server_home, proc)
        assert pgid != os.getpgid(proc.pid)  # its own group, outside update.sh's
        proc.send_signal(signal.SIGKILL)
        out, err = proc.communicate(timeout=20)  # the orphan holds none of our pipes
        assert _group_alive(pgid)  # the orphaned fetch is still running
        if lock == "flock":
            assert _flock_free(server_home)  # the orphan does not hold the lock
        else:
            lock_dir = server_home / "platform-data" / "update.lock.d"
            assert int((lock_dir / "pid").read_text()) == proc.pid  # stale, its owner is dead
        assert not (server_home / "platform-data" / "update.failed").exists()
        # The next run has another TZ (cron versus a login shell); the start-time check must
        # still match (Reviewer Medium on adb93ab: ps lstart is local time).
        nxt = _run(server_home, origin.url, TZ="UTC", LC_ALL="C", **LOCK_MODES[lock])
        assert nxt.returncode == 0, _out(nxt)
        assert f"stopped an orphaned fetch (process group {pgid})" in _log(server_home)
        assert _group_gone_soon(pgid, timeout=2)
        assert os.readlink(server_home / "platform-base").endswith(origin.second)
        assert not (server_home / "platform-data" / "update.fetch").exists()
        assert not (server_home / "platform-data" / "update.lock.d").exists()
        assert not (server_home / "platform-data" / "update.failed").exists()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if pgid and _group_alive(pgid):
            os.killpg(pgid, 9)  # the fetch this test started


def test_the_fetch_record_holds_the_leaders_own_start_ticks(origin, server_home, stalled_port):
    """The record update.sh itself writes (not one written by a test) must pair the fetch leader's
    pid with that same process's /proc field 22 and this boot's id (Reviewer Medium on ddab073:
    $BASHPID inside $(...) named the command substitution's child, off by a tick in ~3% of runs)."""
    _pin(server_home, origin.second)
    stalled = f"https://127.0.0.1:{stalled_port}/platform-base.git"
    proc = _start(server_home, stalled, PLATFORM_GIT_STALL_SECONDS="30",
                  PLATFORM_TEST_ALLOW_LOOPBACK_HTTP="")
    pgid = None
    try:
        pgid = _wait_for_fetch_group(server_home, proc)
        pid, start, boot = (server_home / "platform-data" / "update.fetch").read_text().split()
        assert int(pid) == pgid
        assert start == _boot_start(pgid)
        assert boot == open("/proc/sys/kernel/random/boot_id").read().strip()
    finally:
        proc.kill()
        proc.wait()
        if pgid and _group_alive(pgid):
            os.killpg(pgid, 9)  # the fetch this test started


@pytest.mark.parametrize("lock", list(LOCK_MODES))
@pytest.mark.parametrize("sig", ["TERM", "INT"])
def test_term_or_ctrl_c_during_a_stalled_fetch_stops_at_once(
        origin, server_home, stalled_port, sig, lock):
    """TERM or INT stops the stalled fetch group at once (not after 3 x 30s), frees the lock and
    leaves no latch, so the next run deploys."""
    import signal
    import time
    _pin(server_home, origin.second)
    stalled = f"https://127.0.0.1:{stalled_port}/platform-base.git"
    proc = _start(server_home, stalled, PLATFORM_GIT_STALL_SECONDS="30",
                  PLATFORM_TEST_ALLOW_LOOPBACK_HTTP="", **LOCK_MODES[lock])
    pgid = None
    try:
        pgid = _wait_for_fetch_group(server_home, proc)
        start = time.monotonic()
        proc.send_signal(getattr(signal, "SIG" + sig))
        out, err = proc.communicate(timeout=60)
        elapsed = time.monotonic() - start
        assert proc.returncode == 1, out + err
        assert elapsed < 5, elapsed
        assert _group_gone_soon(pgid, timeout=5)
        assert not (server_home / "platform-data" / "update.failed").exists()
        assert not (server_home / "platform-data" / "update.lock.d").exists()
        if lock == "flock":
            assert _flock_free(server_home)
        assert not (server_home / "platform-base").exists()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if pgid and _group_alive(pgid):
            os.killpg(pgid, 9)  # the fetch this test started
    nxt = _run(server_home, origin.url, **LOCK_MODES[lock])
    assert nxt.returncode == 0, _out(nxt)
    assert os.readlink(server_home / "platform-base").endswith(origin.second)


def test_git_lock_files_left_by_a_killed_fetch_are_cleared(origin, server_home):
    """A fetch KILLed mid-update can leave refs/...lock in the cache; with its record on disk the
    next run clears them (the group is gone) instead of failing every cron run."""
    _live_site(origin, server_home)
    _fake_venv(server_home)
    cache = server_home / ".platform-base-cache.git"
    stale = cache / "refs" / "remotes" / "deploy" / "main.lock"
    stale.write_text("0" * 40 + "\n")
    top = [cache / "packed-refs.lock", cache / "shallow.lock"]  # top-level locks too (Reviewer Low 3)
    for path in top:
        path.write_text("")
    (server_home / "platform-data" / "update.fetch").write_text("4194999 Mon Jan  1 00:00:00 2001\n")
    proc = _run(server_home, origin.url, origin.second)
    assert proc.returncode == 0, _out(proc)
    assert not stale.exists()
    assert not any(path.exists() for path in top)
    assert not (server_home / "platform-data" / "update.fetch").exists()
    assert os.readlink(server_home / "platform-base").endswith(origin.second)


def _boot_start(pid):
    stat = open(f"/proc/{pid}/stat").read()
    return "boot:" + stat.rsplit(") ", 1)[1].split()[19]


def _record_group(server_home, start, boot=None):
    """A live group leader (like an orphaned fetch) and a fetch record naming it."""
    # Not our child (setsid in a shell that exits), so a KILLed leader is reaped by init and no
    # zombie keeps the group looking alive, as with a real orphan.
    out = subprocess.run(["sh", "-c", "setsid sleep 60 </dev/null >/dev/null 2>&1 & echo $!"],
                         capture_output=True, text=True, check=True)
    pid = int(out.stdout)
    rec = start if start is not None else _boot_start(pid)
    if boot is None:
        boot = open("/proc/sys/kernel/random/boot_id").read().strip()
    (server_home / "platform-data" / "update.fetch").write_text(f"{pid} {rec} {boot}\n")
    return pid


@pytest.mark.parametrize("tz", ["UTC", "America/Los_Angeles", "Asia/Kolkata"])
def test_a_live_pid_with_another_start_time_is_never_signalled(origin, server_home, tz):
    """A recorded pid that now belongs to another process (reused pid) is left alone, whatever
    the TZ, while the cache cleanup and the deploy still go ahead."""
    _live_site(origin, server_home)
    _fake_venv(server_home)
    other = _record_group(server_home, "boot:1")
    try:
        proc = _run(server_home, origin.url, origin.second, TZ=tz, LC_ALL="C")
        assert proc.returncode == 0, _out(proc)
        assert _group_alive(other)  # never signalled
        assert "stopped an orphaned fetch" not in _log(server_home)
        assert not (server_home / "platform-data" / "update.fetch").exists()
    finally:
        if _group_alive(other):
            os.killpg(other, 9)  # the sleep this test started


@pytest.mark.parametrize("tz", ["UTC", "America/Los_Angeles"])
def test_a_recorded_group_is_stopped_whatever_the_tz(origin, server_home, tz):
    """The record's start time comes from /proc, so a TZ that differs from the killed run's still
    matches, and the orphan group is stopped before the cache is used."""
    _live_site(origin, server_home)
    _fake_venv(server_home)
    orphan = _record_group(server_home, None)
    try:
        proc = _run(server_home, origin.url, origin.second, TZ=tz, LC_ALL="C")
        assert proc.returncode == 0, _out(proc)
        assert _group_gone_soon(orphan, timeout=2)
        assert f"stopped an orphaned fetch (process group {orphan})" in _log(server_home)
    finally:
        if _group_alive(orphan):
            os.killpg(orphan, 9)  # the sleep this test started


def test_a_record_from_another_boot_is_stale_and_nothing_is_signalled(origin, server_home):
    """A matching pid and start time under another boot id is a new process after a reboot, so
    it is never signalled; the record and the cache locks are still cleared and the run deploys."""
    _live_site(origin, server_home)
    _fake_venv(server_home)
    lock = server_home / ".platform-base-cache.git" / "packed-refs.lock"
    lock.write_text("")
    other = _record_group(server_home, None, boot="00000000-0000-0000-0000-000000000000")
    try:
        proc = _run(server_home, origin.url, origin.second)
        assert proc.returncode == 0, _out(proc)
        assert _group_alive(other)
        assert "stopped an orphaned fetch" not in _log(server_home)
        assert not lock.exists()
        assert not (server_home / "platform-data" / "update.fetch").exists()
    finally:
        if _group_alive(other):
            os.killpg(other, 9)  # the sleep this test started


# Follow mode (ab0-follow-main): a pin of exactly "follow-main" tracks the tip of main.

def test_follow_main_pin_deploys_the_tip_of_main(origin, server_home):
    _pin(server_home, "follow-main")
    proc = _run(server_home, origin.url)
    assert proc.returncode == 0, _out(proc)
    assert os.readlink(server_home / "platform-base") == str(server_home / "releases" / origin.second)
    assert not (server_home / "releases" / origin.side).exists()
    assert "following main" in _msgs(proc, server_home)


def test_follow_main_picks_up_a_new_main_commit_and_backs_up_first(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home)
    _pin(server_home, "follow-main")
    assert _run(server_home, origin.url).returncode == 0
    third = origin.push_main("app.txt", "v3\n")
    proc = _run(server_home, origin.url)  # the next cron run, no new pin written
    assert proc.returncode == 0, _out(proc)
    assert os.readlink(server_home / "platform-base") == str(server_home / "releases" / third)
    assert (server_home / "platform-base" / "app.txt").read_text() == "v3\n"
    assert any(third[:12] in b.name for b in _backups(server_home))
    again = _run(server_home, origin.url)
    assert again.returncode == 0 and "already at " + third in _msgs(again, server_home)


def test_follow_main_failed_run_latches_like_a_pinned_sha(origin, server_home):
    _live_site(origin, server_home)
    _fake_venv(server_home, fail="flask")
    _pin(server_home, "follow-main")
    proc = _run(server_home, origin.url)
    assert proc.returncode == 1
    assert (server_home / "platform-data" / "update.failed").exists()
    assert os.readlink(server_home / "platform-base") == str(server_home / "releases" / origin.first)
    origin.push_main("app.txt", "v3\n")
    later = _run(server_home, origin.url)
    assert later.returncode == 1 and "an earlier run failed" in _msgs(later, server_home)


def test_follow_main_freezes_again_when_a_sha_is_pinned(origin, server_home):
    _pin(server_home, "follow-main")
    assert _run(server_home, origin.url).returncode == 0
    _settings_file(server_home)
    _make_db(server_home)
    _fake_venv(server_home)
    _pin(server_home, origin.second)  # Danny freezes the site on this SHA
    third = origin.push_main("app.txt", "v3\n")
    proc = _run(server_home, origin.url)
    assert proc.returncode == 0 and "already at " + origin.second in _msgs(proc, server_home)
    assert not (server_home / "releases" / third).exists()


@pytest.mark.parametrize("content", ["follow-main ", "Follow-Main", "follow-main-x", "follow"])
def test_only_the_exact_follow_main_pin_follows(origin, server_home, content):
    _pin(server_home, content)
    proc = _run(server_home, origin.url)
    if content == "follow-main ":
        assert proc.returncode == 0, _out(proc)  # surrounding spaces are stripped like a SHA pin
    else:
        assert proc.returncode == 1 and "full 40 character" in _msgs(proc, server_home)
        _nothing_changed(server_home, origin)


def test_follow_main_is_never_taken_from_an_argument(origin, server_home):
    proc = _run(server_home, origin.url, "follow-main")
    assert proc.returncode == 1 and "full 40 character" in _msgs(proc, server_home)
    _nothing_changed(server_home, origin)


def test_rollback_refuses_a_follow_main_pin(origin, server_home):
    _pin(server_home, "follow-main")
    proc = _run(server_home, origin.url, "--rollback")
    assert proc.returncode == 1 and "not follow-main" in _msgs(proc, server_home)
    _nothing_changed(server_home, origin)
