"""d1: the DreamHost shared hosting entry (deploy/dreamhost/).

Offline. Builds the production app from a settings file in tmp_path, the way dispatch.fcgi does
on the server, and checks every refusal. Each guard has its own test that fails if the guard is
removed. See docs/deploy-dreamhost.md.
"""
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from platform_app import BASE_DIR, create_app
from platform_app.core.config import SECRET_KEY_PLACEHOLDERS, check_secret_key

ROOT = Path(BASE_DIR)
DH = ROOT / "deploy" / "dreamhost"
GOOD_KEY = "d1-offline-test-key-not-real-0123456789"

_spec = importlib.util.spec_from_file_location("dreamhost_wsgi", DH / "dreamhost_wsgi.py")
dreamhost_wsgi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dreamhost_wsgi)

ENV_NAMES = ("ENV_FILE", "APP_ENV", "SECRET_KEY", "SIGNUP_MODE", "DATABASE_URL", "SESSION_COOKIE_SECURE",
             "CONNECTOR_RAW_ARCHIVE_DIR", "CONNECTOR_ALLOW_NETWORK", "SCHEDULER_ENABLED")


def _settings(tmp_path, drop=(), **extra):
    values = {
        "APP_ENV": "production",
        "SECRET_KEY": GOOD_KEY,
        "SIGNUP_MODE": "invite",
        "DATABASE_URL": f"sqlite:///{tmp_path / 'platform.db'}",
        "CONNECTOR_RAW_ARCHIVE_DIR": str(tmp_path / "raw_archive"),
        "CONNECTOR_ALLOW_NETWORK": "false",
        "SCHEDULER_ENABLED": "false",
    }
    values.update(extra)
    path = tmp_path / "platform.env"
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items() if k not in drop))
    path.chmod(0o600)
    return path


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    """build_app writes ENV_FILE and APP_ENV; monkeypatch puts the old values back."""
    for name in ENV_NAMES:
        monkeypatch.setenv(name, "placeholder")
        monkeypatch.delenv(name)
    code = tmp_path / "code"
    code.mkdir()
    return SimpleNamespace(mp=monkeypatch, code=str(code))


def _build(clean_env, path):
    return dreamhost_wsgi.build_app(str(path), base_dir=clean_env.code)


def test_build_app_is_production_and_safe(tmp_path, clean_env):
    app = _build(clean_env, _settings(tmp_path))
    assert app.config["ENV_NAME"] == "production"
    assert app.debug is False
    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["REMEMBER_COOKIE_SECURE"] is True
    assert app.config["REMEMBER_COOKIE_SAMESITE"] == "Lax"
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SIGNUP_MODE"] == "invite"
    assert app.config["SQLALCHEMY_DATABASE_URI"] == f"sqlite:///{tmp_path / 'platform.db'}"
    assert app.config["CONNECTOR_ALLOW_NETWORK"] is False


def test_app_env_defaults_to_production(tmp_path, clean_env):
    app = _build(clean_env, _settings(tmp_path, drop=("APP_ENV",)))
    assert app.config["ENV_NAME"] == "production"


def test_fcgi_script_name_is_hidden_from_links(tmp_path, clean_env):
    # The test client takes SCRIPT_NAME from the base_url path (environ_base cannot set it), so
    # the base_url carries /dispatch.fcgi the way Apache's rewrite does.
    app = _build(clean_env, _settings(tmp_path))
    client = app.test_client()
    fcgi = "https://platform.example/dispatch.fcgi"
    live = client.get("/health/live", base_url=fcgi)
    assert live.status_code == 200
    resp = client.get("/search", base_url=fcgi)
    assert resp.status_code == 302
    assert resp.headers["Location"] == "/login?next=/search"
    assert "dispatch.fcgi" not in resp.headers["Location"]
    signup = client.get("/signup", base_url="https://platform.example")
    assert signup.status_code == 404  # invite only


def test_without_strip_script_name_links_would_leak_fcgi(tmp_path, clean_env):
    """Proves the test above can fail: the unwrapped app puts dispatch.fcgi in the redirect."""
    app = _build(clean_env, _settings(tmp_path))
    assert isinstance(app.wsgi_app, dreamhost_wsgi.StripScriptName)
    app.wsgi_app = app.wsgi_app.app
    resp = app.test_client().get("/search", base_url="https://platform.example/dispatch.fcgi")
    assert resp.status_code == 302
    assert resp.headers["Location"].startswith("/dispatch.fcgi/login")


# Secret key: missing, every shipped placeholder, and short keys all refuse.

def _example_placeholder():
    for line in (DH / "platform.env.example").read_text().splitlines():
        if line.startswith("SECRET_KEY="):
            return line.split("=", 1)[1]
    raise AssertionError("platform.env.example has no SECRET_KEY line")


def test_missing_secret_key_refuses(tmp_path, clean_env):
    with pytest.raises(RuntimeError, match="SECRET_KEY must be set"):
        _build(clean_env, _settings(tmp_path, drop=("SECRET_KEY",)))


def test_example_file_placeholder_is_in_the_refused_list():
    assert _example_placeholder().lower() in SECRET_KEY_PLACEHOLDERS


@pytest.mark.parametrize("key", sorted({*SECRET_KEY_PLACEHOLDERS, "REPLACE-ME", "changeme",
                                        "dev-only-insecure-secret-key", "testing-secret"}))
def test_placeholder_secret_key_refuses(tmp_path, clean_env, key):
    with pytest.raises(RuntimeError, match="SECRET_KEY is a placeholder"):
        _build(clean_env, _settings(tmp_path, SECRET_KEY=key))


def test_shipped_example_placeholder_refuses(tmp_path, clean_env):
    with pytest.raises(RuntimeError, match="SECRET_KEY is a placeholder"):
        _build(clean_env, _settings(tmp_path, SECRET_KEY=_example_placeholder()))


@pytest.mark.parametrize("key", ["x", "a" * 31])
def test_short_secret_key_refuses(tmp_path, clean_env, key):
    with pytest.raises(RuntimeError, match="at least 32 characters"):
        _build(clean_env, _settings(tmp_path, SECRET_KEY=key))


@pytest.mark.parametrize("key", [" replace-me ", "\tREPLACE-ME\n", "  ChangeMe", "secret  "])
def test_placeholder_with_whitespace_or_case_refuses(key):
    with pytest.raises(RuntimeError, match="SECRET_KEY is a placeholder"):
        check_secret_key(key)


@pytest.mark.parametrize("key", [" " * 32, " " * 40, "\t" * 32, "  " + "a" * 31 + "  "])
def test_whitespace_does_not_count_toward_key_length(key):
    with pytest.raises(RuntimeError, match="at least 32 characters"):
        check_secret_key(key)


def test_32_character_key_is_enough(tmp_path, clean_env):
    app = _build(clean_env, _settings(tmp_path, SECRET_KEY="k" * 32))
    assert len(app.config["SECRET_KEY"]) == 32


def test_check_safe_refuses_short_key_even_if_config_skipped():
    with pytest.raises(RuntimeError, match="at least 32 characters"):
        dreamhost_wsgi.check_safe(_fake_app(SECRET_KEY="short"))


# check_safe: one test per guard, on an otherwise safe app, so removing any guard fails a test.

def _fake_app(debug=False, **overrides):
    config = {"DEBUG": False, "ENV_NAME": "production", "SESSION_COOKIE_SECURE": True,
              "REMEMBER_COOKIE_SECURE": True, "SIGNUP_MODE": "invite", "SECRET_KEY": GOOD_KEY}
    config.update(overrides)
    return SimpleNamespace(debug=debug, config=config)


def test_check_safe_accepts_safe_app():
    dreamhost_wsgi.check_safe(_fake_app())


@pytest.mark.parametrize("app, problem", [
    (_fake_app(debug=True), "debug mode is on"),
    (_fake_app(DEBUG=True), "debug mode is on"),
    (_fake_app(ENV_NAME="testing"), "APP_ENV is 'testing', expected production"),
    (_fake_app(ENV_NAME="development"), "APP_ENV is 'development', expected production"),
    (_fake_app(SESSION_COOKIE_SECURE=False), "session cookie is not HTTPS only"),
    (_fake_app(REMEMBER_COOKIE_SECURE=False), "remember cookie is not HTTPS only"),
    (_fake_app(SIGNUP_MODE="open"), "SIGNUP_MODE is not invite"),
    (_fake_app(SECRET_KEY="replace-me"), "SECRET_KEY is a placeholder"),
])
def test_check_safe_each_guard(app, problem):
    with pytest.raises(RuntimeError, match=problem):
        dreamhost_wsgi.check_safe(app)


@pytest.mark.parametrize("extra, problem", [
    ({"SIGNUP_MODE": "open"}, "SIGNUP_MODE is not invite"),
    ({"SESSION_COOKIE_SECURE": "false"}, "session cookie is not HTTPS only"),
    ({"APP_ENV": "development"}, "debug mode is on"),
])
def test_unsafe_settings_refuse_end_to_end(tmp_path, clean_env, extra, problem):
    with pytest.raises(RuntimeError, match=problem):
        _build(clean_env, _settings(tmp_path, **extra))


# The settings file and the code folder.

def test_missing_settings_file_refuses(tmp_path, clean_env):
    with pytest.raises(RuntimeError, match="Settings file not found"):
        _build(clean_env, tmp_path / "nope.env")


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o644, 0o660, 0o601])
def test_settings_file_readable_by_others_refuses(tmp_path, clean_env, mode):
    path = _settings(tmp_path)
    path.chmod(mode)
    with pytest.raises(RuntimeError, match="readable by others"):
        _build(clean_env, path)


def test_settings_path_that_is_not_a_regular_file_refuses(tmp_path, clean_env):
    folder = tmp_path / "platform.env"
    folder.mkdir()
    folder.chmod(0o700)  # ours and private, so only the regular file check can refuse it
    with pytest.raises(RuntimeError, match="is not a regular file"):
        _build(clean_env, folder)


def test_settings_fifo_refuses(tmp_path, clean_env):
    fifo = tmp_path / "platform.env"
    os.mkfifo(fifo, 0o600)
    with pytest.raises(RuntimeError, match="is not a regular file"):
        dreamhost_wsgi.check_env_file(str(fifo))


def test_settings_file_owned_by_someone_else_refuses(tmp_path, clean_env):
    path = _settings(tmp_path)
    clean_env.mp.setattr(dreamhost_wsgi.os, "getuid", lambda: os.stat(path).st_uid + 1)
    with pytest.raises(RuntimeError, match="not owned by this user"):
        dreamhost_wsgi.check_env_file(str(path))


def test_repo_dot_env_refuses(tmp_path, clean_env):
    Path(clean_env.code, ".env").write_text("SIGNUP_MODE=open\n")
    with pytest.raises(RuntimeError, match=r"\.env exists"):
        _build(clean_env, _settings(tmp_path))


def test_default_env_file_is_outside_the_web_root():
    path = dreamhost_wsgi.default_env_file("/home/dhuser")
    assert path == "/home/dhuser/platform-data/platform.env"
    assert not path.startswith("/home/dhuser/platform.sourflour.org")


# Config classes behind the entry.

def test_staging_sets_secure_lax_remember_cookie(clean_env):
    clean_env.mp.setenv("SECRET_KEY", GOOD_KEY)
    clean_env.mp.setenv("DATABASE_URL", "sqlite://")
    app = create_app("staging")
    assert app.config["REMEMBER_COOKIE_SECURE"] is True
    assert app.config["REMEMBER_COOKIE_SAMESITE"] == "Lax"
    assert app.config["PREFERRED_URL_SCHEME"] == "https"


def test_staging_refuses_placeholder_key(clean_env):
    clean_env.mp.setenv("SECRET_KEY", "replace-me")
    clean_env.mp.setenv("DATABASE_URL", "sqlite://")
    with pytest.raises(RuntimeError, match="SECRET_KEY is a placeholder"):
        create_app("staging")


# Deploy files.

def test_deploy_files_are_consistent():
    fcgi = (DH / "dispatch.fcgi").read_text()
    assert fcgi.startswith("#!/home/DH_USER/venv-platform/bin/python3\n")
    assert os.access(DH / "dispatch.fcgi", os.X_OK)
    assert 'os.path.join(APP_DIR, "deploy", "dreamhost")' in fcgi
    assert "from dreamhost_wsgi import build_app" in fcgi
    assert "WSGIServer(build_app()).run()" in fcgi
    reqs = (DH / "requirements-dreamhost.txt").read_text()
    assert "flup==1.0.3" in reqs and reqs.count("--hash=sha256:") == 2
    assert not (ROOT / "dreamhost_wsgi.py").exists() and not (ROOT / "requirements-dreamhost.txt").exists()
    for path in [*DH.iterdir(), ROOT / "docs" / "deploy-dreamhost.md"]:
        if path.is_file() and path.suffix != ".pyc":
            text = path.read_text()
            assert "\u2013" not in text and "\u2014" not in text, path


def test_htaccess_denies_and_redirects():
    h = (DH / "htaccess.example").read_text()
    assert "AddHandler fcgid-script .fcgi" in h
    assert '<FilesMatch "(^\\.|\\.(env|db|sqlite|sqlite3|py|pyc|git)$)">' in h
    assert "Require all denied" in h
    assert "RewriteRule (^|/)\\.git(/|$) - [F,L]" in h
    assert "RewriteCond %{HTTPS} !=on" in h
    assert "RewriteRule ^ https://platform.sourflour.org%{REQUEST_URI} [R=301,L]" in h
    assert "Strict-Transport-Security" in h


def test_docs_use_git_archive_and_key_only():
    doc = (ROOT / "docs" / "deploy-dreamhost.md").read_text()
    assert "git archive" in doc
    assert "rsync" not in doc and "scp " not in doc
    assert "umask 077" in doc
    assert "create-user" in doc and "--role owner" in doc
    assert "authorized_keys" not in doc and "ssh -i" not in doc  # the box cannot SSH out
    assert "deploy/dreamhost/update.sh" in doc
    assert "chmod 600 ~/platform-data/github-token" in doc
    assert "## Danny's one-time GitHub setup" in doc
    assert "read -rs TOKEN" in doc
    assert "PLATFORM_REPO_URL=https://github.com/SheepMiner/platform-base-releases.git" in doc
    assert "needs Danny's OK" in doc and "deploy approval" in doc
    assert "no pin, nothing deployed" in doc
    assert "tip of `main` is" not in doc
    # test-change (ab0-follow-main, Danny's decision Dec 23, 2026): the doc may describe following
    # `main` only as the explicit `follow-main` pin that Danny writes, never as a default.
    assert "Danny writes the single line `follow-main`" in doc
    assert "`follow-main` is read only from the pin file, never from an argument" in doc
    assert "unless the pin is exactly `follow-main`" in doc


def test_docs_only_danny_writes_the_pin_and_the_repo_is_sheepminer():
    doc = (ROOT / "docs" / "deploy-dreamhost.md").read_text()
    assert "only Danny writes it" in doc
    assert "No agent writes `~/platform-data/deploy-sha`, not even after a reviewed pass." in doc
    assert "SheepMiner/platform-base-releases" in doc and "dgabriner/platform-base-releases" not in doc
    assert "1. The repo SheepMiner/platform-base-releases exists (created by Prime at Danny's request)." in doc
    assert "Owner is SheepMiner by Danny's choice (Oct 18, 2026). Do not change it without his OK. Prime created the repo at his request, and nothing gets pushed to it without Danny's OK." in doc
    assert "Danny created it" not in doc and "<owner>" not in doc
    assert "4. Set PLATFORM_REPO_URL=https://github.com/SheepMiner/platform-base-releases.git in ~/platform-data/platform.env." in doc
    assert "export PLATFORM_REPO_URL" not in doc
    assert "limited to the one repo SheepMiner/platform-base-releases" in doc
    assert "agents never create, push to or change it" in doc


def test_docs_cron_rollback_latch_and_upkeep():
    doc = (ROOT / "docs" / "deploy-dreamhost.md").read_text()
    assert "~/platform-base/deploy/dreamhost/update.sh >/dev/null\n" in doc
    cron = doc[doc.index("7. Cron"):doc.index("The cron line needs no repo URL")]
    assert "PLATFORM_REPO_URL" not in cron
    rb = doc[doc.index("Do it in this order:"):]
    order = ["dispatch.fcgi.off", "Restore the backup", "deploy-sha", "--rollback", "Bring the site back up"]
    assert [rb.index(step) for step in order] == sorted(rb.index(step) for step in order)
    assert "update.failed" in doc and "Can't locate revision" in doc
    assert "reads the live database's `alembic_version`" in doc and "does not write the latch" in doc
    assert "in-progress" in doc and "SIGKILL" in doc and "at that release's head" in doc
    assert "never from the environment it was started with" in doc
    assert "Renewing the token" in doc and "Cleaning up old releases" in doc
    assert "pr13" in doc and "0035" in doc and "0036" in doc
    assert "shared `~/venv-platform` before the swap" in doc
    backup = doc.index("back up the database first")
    assert backup < doc.index("flask db upgrade", backup) < doc.index("swap", backup)


def test_docs_settings_appends_are_idempotent_and_read_like_the_app():
    doc = (ROOT / "docs" / "deploy-dreamhost.md").read_text()
    assert "grep -q '^PLATFORM_REPO_URL=' ~/platform-data/platform.env 2>/dev/null \\\n  || printf" in doc
    assert "grep -q '^SECRET_KEY=' ~/platform-data/platform.env \\\n  || cat deploy/dreamhost/platform.env.example" in doc
    assert "cat deploy/dreamhost/platform.env.example >> ~/platform-data/platform.env   #" not in doc
    assert "python-dotenv's `dotenv_values`" in doc
    assert "a migration never runs without a backup" in doc
    assert "write `postgresql://`" in doc


def test_docs_tick_cron_line_holds_a_flock():
    """A slow tick must not be joined by the next one (SQLite "database is locked", exit 1, mail)."""
    doc = (ROOT / "docs" / "deploy-dreamhost.md").read_text()
    cron = doc[doc.index("7. Cron"):doc.index("The cron line needs no repo URL")]
    tick_lines = [line for line in cron.splitlines() if "jobs tick" in line and "flask" in line]
    assert tick_lines == ["cd ~/platform-base && ENV_FILE=~/platform-data/platform.env "
                          "flock -n ~/platform-data/jobs.lock ~/venv-platform/bin/flask --app wsgi "
                          "jobs tick >>~/platform-data/jobs.log"]
    assert "jobs run" not in cron
    # setup checks for flock before the tick line goes in, so a host without it is told once
    check = ('command -v flock >/dev/null 2>&1 && echo "flock ok" \\\n'
             '  || echo "STOP: flock is missing; do not add the jobs tick line, tell Coder" >&2\n')
    assert check in cron
    assert cron.index(check) < cron.index(tick_lines[0])
    import shutil
    import subprocess
    bash = shutil.which("bash")
    missing = subprocess.run([bash, "-c", check], env={"PATH": "/nonexistent"}, capture_output=True,
                             text=True, timeout=10)
    assert missing.stdout == "" and "STOP: flock is missing" in missing.stderr
    if shutil.which("flock"):
        found = subprocess.run([bash, "-c", check], capture_output=True, text=True, timeout=10)
        assert found.stdout == "flock ok\n" and found.stderr == ""
    jobs = (ROOT / "docs" / "jobs.md").read_text()
    assert "flock -n ~/platform-data/jobs.lock" in jobs
    assert "the traceback, redacted by `redact_text`" in jobs and "is logged to stderr" not in jobs
