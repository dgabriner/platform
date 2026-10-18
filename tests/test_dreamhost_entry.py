"""d1: the DreamHost shared hosting entry (dreamhost_wsgi.py, deploy/dreamhost/).

Offline. Builds the production app from a settings file in tmp_path, the way dispatch.fcgi does
on the server, and checks the safety refusals. See docs/deploy-dreamhost.md.
"""
import os
from pathlib import Path

import pytest

import dreamhost_wsgi
from platform_app import BASE_DIR

ROOT = Path(BASE_DIR)
DH = ROOT / "deploy" / "dreamhost"


def _settings(tmp_path, **extra):
    values = {
        "APP_ENV": "production",
        "SECRET_KEY": "d1-test-secret-not-real",
        "SIGNUP_MODE": "invite",
        "DATABASE_URL": f"sqlite:///{tmp_path / 'platform.db'}",
        "CONNECTOR_RAW_ARCHIVE_DIR": str(tmp_path / "raw_archive"),
        "CONNECTOR_ALLOW_NETWORK": "false",
        "SCHEDULER_ENABLED": "false",
    }
    values.update(extra)
    path = tmp_path / "platform.env"
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
    return path


@pytest.fixture
def clean_env(monkeypatch):
    """build_app writes ENV_FILE and APP_ENV; monkeypatch puts the old values back."""
    for name in ("ENV_FILE", "APP_ENV", "SECRET_KEY", "SIGNUP_MODE", "DATABASE_URL",
                 "SESSION_COOKIE_SECURE", "CONNECTOR_RAW_ARCHIVE_DIR", "CONNECTOR_ALLOW_NETWORK",
                 "SCHEDULER_ENABLED"):
        monkeypatch.setenv(name, "placeholder")
        monkeypatch.delenv(name)
    yield monkeypatch


def test_build_app_is_production_and_safe(tmp_path, clean_env):
    app = dreamhost_wsgi.build_app(str(_settings(tmp_path)))
    assert app.config["ENV_NAME"] == "production"
    assert app.debug is False
    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["REMEMBER_COOKIE_SECURE"] is True
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SIGNUP_MODE"] == "invite"
    assert app.config["SQLALCHEMY_DATABASE_URI"] == f"sqlite:///{tmp_path / 'platform.db'}"
    assert app.config["CONNECTOR_ALLOW_NETWORK"] is False


def test_fcgi_script_name_is_hidden_from_links(tmp_path, clean_env):
    app = dreamhost_wsgi.build_app(str(_settings(tmp_path)))
    client = app.test_client()
    live = client.get("/health/live", base_url="https://platform.example",
                      environ_base={"SCRIPT_NAME": "/dispatch.fcgi"})
    assert live.status_code == 200
    resp = client.get("/search", base_url="https://platform.example",
                      environ_base={"SCRIPT_NAME": "/dispatch.fcgi"})
    assert resp.status_code == 302
    assert resp.headers["Location"] == "/login?next=/search"
    signup = client.get("/signup", base_url="https://platform.example")
    assert signup.status_code == 404  # invite only


def test_missing_settings_file_refuses(tmp_path, clean_env):
    with pytest.raises(RuntimeError, match="Settings file not found"):
        dreamhost_wsgi.build_app(str(tmp_path / "nope.env"))


def test_missing_secret_key_refuses(tmp_path, clean_env):
    path = _settings(tmp_path)
    path.write_text(path.read_text().replace("SECRET_KEY=d1-test-secret-not-real\n", ""))
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        dreamhost_wsgi.build_app(str(path))


@pytest.mark.parametrize("extra, problem", [
    ({"SIGNUP_MODE": "open"}, "SIGNUP_MODE is not invite"),
    ({"SESSION_COOKIE_SECURE": "false"}, "cookies are not HTTPS only"),
    ({"APP_ENV": "development"}, "debug mode is on"),
])
def test_unsafe_settings_refuse(tmp_path, clean_env, extra, problem):
    with pytest.raises(RuntimeError, match=problem):
        dreamhost_wsgi.build_app(str(_settings(tmp_path, **extra)))


def test_default_env_file_is_outside_the_web_root():
    path = dreamhost_wsgi.default_env_file("/home/dhuser")
    assert path == "/home/dhuser/platform-data/platform.env"
    assert not path.startswith("/home/dhuser/platform.sourflour.org")


def test_deploy_files_are_consistent():
    fcgi = (DH / "dispatch.fcgi").read_text()
    assert fcgi.startswith("#!/home/DH_USER/venv-platform/bin/python3\n")
    assert os.access(DH / "dispatch.fcgi", os.X_OK)
    assert "from dreamhost_wsgi import build_app" in fcgi
    assert "WSGIServer(build_app()).run()" in fcgi
    htaccess = (DH / "htaccess.example").read_text()
    assert "AddHandler fcgid-script .fcgi" in htaccess
    assert "RewriteCond %{HTTPS} !=on" in htaccess
    env = (DH / "platform.env.example").read_text()
    assert "SIGNUP_MODE=invite" in env and "APP_ENV=production" in env
    assert "SECRET_KEY=replace-me" in env
    reqs = (ROOT / "requirements-dreamhost.txt").read_text().split("\n")
    assert "-r requirements.txt" in reqs and "flup==1.0.3" in reqs
    for path in [*DH.iterdir(), ROOT / "dreamhost_wsgi.py", ROOT / "docs" / "deploy-dreamhost.md"]:
        text = path.read_text()
        assert "\u2013" not in text and "\u2014" not in text, path
