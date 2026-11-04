"""GET /version: deployed SHA for handoff, with nothing else from the env or the file."""
import os
from pathlib import Path

import pytest

from platform_app import BASE_DIR
from platform_app.core.version import deployed_sha

SHA = "0123456789abcdef0123456789abcdef01234567"
OTHER = "abcdef0123456789abcdef0123456789abcdef01"
LEAK = "leak-hostname.example.invalid"
PATH_LEAK = "leak-version-file-path"


@pytest.fixture(autouse=True)
def _clear_version_env(monkeypatch):
    monkeypatch.delenv("APP_GIT_SHA", raising=False)
    monkeypatch.delenv("VERSION_FILE", raising=False)


def test_version_sha_from_env(client, monkeypatch):
    monkeypatch.setenv("APP_GIT_SHA", SHA)
    r = client.get("/version")
    assert r.status_code == 200
    assert r.json == {"sha": SHA, "short": SHA[:7], "app_env": "testing"}
    assert r.headers["Cache-Control"] == "no-store"


def test_uppercase_hex_env_is_a_sha(client, monkeypatch):
    monkeypatch.setenv("APP_GIT_SHA", SHA.upper())
    assert client.get("/version").json == {
        "sha": SHA.upper(), "short": SHA.upper()[:7], "app_env": "testing"}


def test_version_sha_from_file(client, monkeypatch, tmp_path):
    path = tmp_path / "sha.txt"
    path.write_text(SHA + "\n" + LEAK + "\n")
    monkeypatch.setenv("VERSION_FILE", str(path))
    r = client.get("/version")
    assert r.json == {"sha": SHA, "short": SHA[:7], "app_env": "testing"}
    assert LEAK not in r.get_data(as_text=True)
    assert str(path) not in r.get_data(as_text=True)


def test_invalid_env_falls_through_to_file(client, monkeypatch, tmp_path):
    path = tmp_path / "sha.txt"
    path.write_bytes(OTHER.encode() + b"\r\n")
    monkeypatch.setenv("APP_GIT_SHA", "not-a-sha")
    monkeypatch.setenv("VERSION_FILE", str(path))
    assert client.get("/version").json["sha"] == OTHER
    assert "not-a-sha" not in client.get("/version").get_data(as_text=True)


def test_env_wins_over_file(client, monkeypatch, tmp_path):
    path = tmp_path / "sha.txt"
    path.write_text(OTHER + "\n")
    monkeypatch.setenv("APP_GIT_SHA", SHA)
    monkeypatch.setenv("VERSION_FILE", str(path))
    body = client.get("/version").json
    assert body["sha"] == SHA and body["short"] == SHA[:7]
    assert OTHER not in client.get("/version").get_data(as_text=True)


@pytest.mark.parametrize("raw", [
    "",
    "HEAD",
    SHA[:39],
    SHA + "a",
    SHA + "\n",
    " " + SHA,
    SHA + " ",
    "g" * 40,
    LEAK,
])
def test_bad_env_is_null_and_not_echoed(client, monkeypatch, raw):
    monkeypatch.setenv("APP_GIT_SHA", raw)
    r = client.get("/version")
    assert r.status_code == 200
    assert r.json["sha"] is None and r.json["short"] is None
    assert r.json["app_env"] == "testing"
    assert set(r.json) == {"sha", "short", "app_env"}
    if raw.strip():
        assert raw.strip() not in r.get_data(as_text=True)


@pytest.mark.parametrize("text", [
    "",
    "\n",
    LEAK + "\n",
    " " + SHA + "\n",
    SHA + " trailing\n",
    SHA + "a\n",
    SHA[:39] + "\n",
    "g" * 40 + "\n",
    "/home/user/" + PATH_LEAK + "\n",
    SHA + "\x00\n",
])
def test_bad_file_is_null_and_not_echoed(client, monkeypatch, tmp_path, text):
    path = tmp_path / PATH_LEAK
    path.write_bytes(text.encode())
    monkeypatch.setenv("VERSION_FILE", str(path))
    r = client.get("/version")
    assert r.status_code == 200
    assert r.json["sha"] is None and r.json["short"] is None
    body = r.get_data(as_text=True)
    assert LEAK not in body
    assert PATH_LEAK not in body
    assert SHA not in body
    assert text.strip() not in body or text.strip() == ""


def test_missing_or_non_file_version_file_is_null(client, monkeypatch, tmp_path):
    missing = tmp_path / PATH_LEAK
    monkeypatch.setenv("VERSION_FILE", str(missing))
    r = client.get("/version")
    assert r.status_code == 200 and r.json["sha"] is None
    assert PATH_LEAK not in r.get_data(as_text=True)
    monkeypatch.setenv("VERSION_FILE", str(tmp_path))
    r = client.get("/version")
    assert r.status_code == 200 and r.json["sha"] is None
    assert str(tmp_path) not in r.get_data(as_text=True)


def test_default_deploy_sha_locations_are_not_read(client, monkeypatch, tmp_path):
    # Never touch the real app root or its parent: deploy-sha there is Danny's.
    # A fake app root under tmp_path, plus cwd, both hold a valid deploy-sha.
    import platform_app

    app_root = tmp_path / "app"
    app_root.mkdir()
    for folder in (tmp_path, app_root):
        (folder / "deploy-sha").write_text(SHA + "\n")
    monkeypatch.setattr(platform_app, "BASE_DIR", str(app_root))
    monkeypatch.chdir(app_root)
    r = client.get("/version")
    assert r.json == {"sha": None, "short": None, "app_env": "testing"}
    assert SHA not in r.get_data(as_text=True)
    assert deployed_sha() is None


def test_fifo_version_file_does_not_hang(client, monkeypatch, tmp_path):
    import threading

    fifo = tmp_path / "sha.fifo"
    os.mkfifo(fifo)
    monkeypatch.setenv("VERSION_FILE", str(fifo))
    result = {}
    worker = threading.Thread(target=lambda: result.update(sha=deployed_sha()), daemon=True)
    worker.start()
    worker.join(timeout=5)
    if worker.is_alive():
        # Unblock the hung open so the thread can finish, then fail.
        fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
        os.close(fd)
        pytest.fail("VERSION_FILE pointing at a FIFO blocked the request")
    assert result == {"sha": None}
    assert client.get("/version").json["sha"] is None


def test_file_read_is_capped(monkeypatch, tmp_path):
    path = tmp_path / "sha.txt"
    path.write_text(SHA + "\n")
    monkeypatch.setenv("VERSION_FILE", str(path))
    sizes = []
    real_fdopen = os.fdopen

    class Spy:
        def __init__(self, handle):
            self._handle = handle

        def __enter__(self):
            self._handle.__enter__()
            return self

        def __exit__(self, *exc):
            return self._handle.__exit__(*exc)

        def readline(self, size=-1):
            sizes.append(size)
            return self._handle.readline(size)

    monkeypatch.setattr(os, "fdopen", lambda *a, **k: Spy(real_fdopen(*a, **k)))
    assert deployed_sha() == SHA
    assert sizes == [64]


def test_long_first_line_is_null(client, monkeypatch, tmp_path):
    path = tmp_path / "sha.txt"
    path.write_text(SHA + "0" * 100 + "\n")
    monkeypatch.setenv("VERSION_FILE", str(path))
    assert client.get("/version").json["sha"] is None


@pytest.mark.parametrize("path", ["/version/", "/versions", "/version/x", "/versionx"])
def test_route_is_exactly_version(client, monkeypatch, path):
    monkeypatch.setenv("APP_GIT_SHA", SHA)
    r = client.get(path)
    assert r.status_code in (302, 404), path
    assert SHA not in r.get_data(as_text=True)


def test_version_is_public_and_not_stored(client):
    r = client.get("/version")
    assert r.status_code == 200
    assert r.is_json
    assert r.headers["Cache-Control"] == "no-store"
    assert r.json == {"sha": None, "short": None, "app_env": "testing"}


def test_other_routes_still_require_login(client):
    assert client.get("/version").status_code == 200
    for path in ("/settings", "/dashboard", "/watchlists/"):
        r = client.get(path)
        assert r.status_code == 302, path
        assert "/login" in r.headers["Location"]


def test_version_request_does_not_shell_out(client, monkeypatch):
    import subprocess

    def boom(*_args, **_kwargs):
        raise AssertionError("version called a shell")

    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(subprocess, "check_output", boom)
    monkeypatch.setattr(os, "system", boom)
    monkeypatch.setenv("APP_GIT_SHA", SHA)
    assert client.get("/version").json["sha"] == SHA


def test_version_source_does_not_shell_out_or_name_a_default_file():
    src = (Path(BASE_DIR) / "platform_app" / "core" / "version.py").read_text()
    for banned in ("subprocess", "os.system", "os.popen", "Popen", "check_output", "deploy-sha", "git"):
        assert banned not in src
