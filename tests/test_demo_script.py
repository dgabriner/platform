"""scripts/demo.sh safety: status is read-only, unknown commands never restart,
and a port held without a pidfile is detected before any reseed.

Never starts gunicorn. Uses a temp DEMO_DIR and a free port >= 5061 (never 5056).
"""

import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "demo.sh"
RESERVED = {5055, 5056, 5057, 5058, 5059, 5060}


def _free_port() -> int:
    for port in range(5061, 5200):
        if port in RESERVED:
            continue
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    pytest.skip("no free port in 5061-5199")


@pytest.fixture
def demo_env(tmp_path):
    demo_dir = tmp_path / "demo"
    demo_dir.mkdir()
    db = demo_dir / "demo.db"
    db.write_bytes(b"sentinel-db")
    port = _free_port()
    env = {
        **os.environ,
        "DEMO_DIR": str(demo_dir),
        "DEMO_DB": str(db),
        "DEMO_PORT": str(port),
        # A VENV with no flask: if the script ever tried to seed, it would fail loudly.
        "VENV": str(tmp_path / "no-venv"),
    }
    return env, demo_dir, db, port


def _run(env, *args):
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.fixture
def sleeper():
    proc = subprocess.Popen(["sleep", "60"])
    yield proc
    proc.kill()
    proc.wait()


@pytest.fixture
def port_holder():
    procs = []

    def hold(port: int):
        code = (
            "import socket,sys,time;s=socket.socket();"
            "s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);"
            f"s.bind(('127.0.0.1',{port}));s.listen();print('ok',flush=True);time.sleep(60)"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", code], stdout=subprocess.PIPE, text=True
        )
        assert proc.stdout.readline().strip() == "ok"
        procs.append(proc)
        return proc

    yield hold
    for proc in procs:
        proc.kill()
        proc.wait()


def _snapshot(demo_dir: Path):
    return sorted(
        (p.name, p.read_bytes(), p.stat().st_mtime_ns) for p in demo_dir.iterdir()
    )


def test_status_is_read_only(demo_env, sleeper):
    env, demo_dir, db, port = demo_env
    pidfile = demo_dir / "demo.pid"
    pidfile.write_text(f"{sleeper.pid}\n")
    before = _snapshot(demo_dir)

    res = _run(env, "status")

    assert res.returncode != 0  # nothing healthy on the temp port
    assert f"pid={sleeper.pid}" in res.stdout
    assert f"port:      {port}" in res.stdout
    assert "health:    down" in res.stdout
    assert _snapshot(demo_dir) == before
    assert db.read_bytes() == b"sentinel-db"
    assert sleeper.poll() is None  # status never kills


def test_status_flags_port_held_without_pidfile(demo_env, port_holder):
    env, demo_dir, db, port = demo_env
    holder = port_holder(port)
    before = _snapshot(demo_dir)

    res = _run(env, "status")

    assert str(holder.pid) in res.stdout
    assert "not in the pidfile" in res.stdout
    assert _snapshot(demo_dir) == before
    assert holder.poll() is None


@pytest.mark.parametrize("cmd", ["stauts", "reload", "--force"])
def test_unknown_command_exits_nonzero_without_side_effects(demo_env, sleeper, cmd):
    env, demo_dir, db, _ = demo_env
    pidfile = demo_dir / "demo.pid"
    pidfile.write_text(f"{sleeper.pid}\n")
    before = _snapshot(demo_dir)

    res = _run(env, cmd)

    assert res.returncode == 2
    assert "usage:" in res.stderr
    assert _snapshot(demo_dir) == before
    assert sleeper.poll() is None


def test_start_refuses_when_port_held_without_pidfile(demo_env, port_holder):
    env, demo_dir, db, port = demo_env
    holder = port_holder(port)
    assert not (demo_dir / "demo.pid").exists()

    res = _run(env, "start")

    assert res.returncode != 0
    assert "already in use" in res.stderr
    assert str(holder.pid) in res.stderr
    assert db.read_bytes() == b"sentinel-db"  # never reseeded
    assert not (demo_dir / "demo.password").exists()
    assert holder.poll() is None  # never killed a stranger
