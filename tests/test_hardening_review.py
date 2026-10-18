"""PR #13 review fixes: remember-me and CSRF, id:rev sessions, token revoke, proxy trust,
Swagger CSRF, backup file modes, restore guards, PGPASSWORD, log redaction."""
import json
import logging
import os
import re
import sqlite3
import stat
from pathlib import Path

import pytest

from platform_app import create_app
from platform_app.core import backup as backup_mod
from platform_app.core.backup import BackupError, perform_backup, perform_restore, pg_target
from platform_app.core.extensions import db as _db
from platform_app.core.models import User
from platform_app.core.observability import JsonFormatter

ROOT = Path(__file__).resolve().parents[1]
GREET = "/api/v1/greetings"


def _mode(path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


# --- sessions, remember-me, CSRF ----------------------------------------------------------------
def test_session_id_carries_auth_rev(app, member):
    assert member.get_id() == f"{member.id}:{member.auth_rev or 0}"


def _remember_only_client(app, member):
    """A browser that signed in with remember-me, then lost its session cookie."""
    first = app.test_client()
    r = first.post("/login", data={"email": member.email, "password": "password123", "remember": "1"})
    assert r.status_code == 302
    cookie = first.get_cookie("remember_token")
    assert cookie is not None
    second = app.test_client()
    second.set_cookie("remember_token", cookie.value)
    return second


def test_remember_cookie_signs_in_until_the_password_changes(app, member):
    browser = _remember_only_client(app, member)
    assert browser.get("/dashboard").status_code == 200
    user = _db.session.get(User, member.id)
    user.change_password("another-good-pass")
    _db.session.commit()
    stale = app.test_client()
    stale.set_cookie("remember_token", browser.get_cookie("remember_token").value)
    assert stale.get("/dashboard").status_code == 302


def test_forged_or_huge_session_ids_do_not_load(app, member):
    from platform_app.core.extensions import login_manager
    loader = login_manager._user_callback
    with app.test_request_context():
        assert loader(f"{member.id}:{member.auth_rev or 0}") is not None
        assert loader(f"{member.id}:99") is None
        for bad in ("99999999999999999999:0", f"{member.id}:x", "x:0", "", "-1:0", f"{member.id}:-1"):
            assert loader(bad) is None, bad


def test_remember_cookie_alone_does_not_skip_api_csrf(app, member):
    browser = _remember_only_client(app, member)
    app.config["CSRF_ENABLED"] = True
    try:
        blocked = browser.post(GREET, json={"name": "R", "message": "via remember"})
        assert blocked.status_code == 400 and b"CSRF" in blocked.data
        cookieless = app.test_client().post(GREET, json={"name": "R", "message": "anon"})
        assert cookieless.status_code == 401  # no cookie at all: exempt from CSRF, then unauthenticated
    finally:
        app.config["CSRF_ENABLED"] = False


def test_token_endpoint_is_csrf_exempt_even_with_a_session(app, client, login, member):
    login(member)
    app.config["CSRF_ENABLED"] = True
    try:
        r = client.post("/api/v1/auth/token", json={"email": member.email, "password": "password123"})
        assert r.status_code == 201
        assert client.post(GREET, json={"name": "A", "message": "B"}).status_code == 400
    finally:
        app.config["CSRF_ENABLED"] = False


def test_password_change_revokes_api_tokens(app, member):
    api = app.test_client()
    issued = api.post("/api/v1/auth/token", json={"email": member.email, "password": "password123"})
    token = issued.json["token"]
    bearer = {"Authorization": f"Bearer {token}"}
    assert api.get(GREET, headers=bearer).status_code == 200
    browser = app.test_client()
    browser.post("/login", data={"email": member.email, "password": "password123"})
    changed = browser.post("/settings", data={
        "form": "password", "current_password": "password123",
        "new_password": "brand-new-pass", "confirm": "brand-new-pass"})
    assert changed.status_code == 302
    assert browser.get("/settings").status_code == 200  # this browser stays signed in
    assert api.get(GREET, headers=bearer).status_code == 401


def test_password_change_clears_the_legacy_token(app, member):
    user = _db.session.get(User, member.id)
    user.api_token_hash = "x" * 64
    _db.session.commit()
    user.change_password("another-good-pass")
    _db.session.commit()
    assert _db.session.get(User, member.id).api_token_hash is None


# --- Swagger -------------------------------------------------------------------------------------
def test_swagger_page_adds_the_csrf_header_from_a_static_file(client):
    html = client.get("/docs").get_data(as_text=True)
    assert "js/swagger-init.js" in html and 'name="csrf-token"' in html
    for line in html.splitlines():
        s = line.strip().lower()
        assert not (s.startswith("<script") and "src=" not in s), line
    js = (ROOT / "platform_app/core/static/js/swagger-init.js").read_text()
    assert "requestInterceptor" in js and "X-CSRFToken" in js and "sameOrigin" in js


# --- proxy trust ---------------------------------------------------------------------------------
@pytest.fixture()
def proxied(monkeypatch):
    def make(hops=None):
        monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
        if hops is None:
            monkeypatch.delenv("PROXY_FOR_HOPS", raising=False)
        else:
            monkeypatch.setenv("PROXY_FOR_HOPS", str(hops))
        app = create_app("testing")

        @app.get("/_probe")
        def _probe():
            from flask import request, url_for
            return {"addr": request.remote_addr, "scheme": request.scheme, "host": request.host,
                    "root": request.script_root, "reset": url_for("auth.login", _external=True)}
        return app.test_client()
    return make


def test_proxy_ignores_forwarded_host_and_prefix(proxied):
    out = proxied().get("/_probe", headers={
        "X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "https",
        "X-Forwarded-Host": "evil.example", "X-Forwarded-Prefix": "/evil"}).json
    assert out["scheme"] == "https"
    assert out["host"] == "localhost" and "evil" not in out["reset"]
    assert out["root"] == ""


def test_proxy_trusts_only_the_configured_hops(proxied):
    hdr = {"X-Forwarded-For": "6.6.6.6, 198.51.100.7, 10.0.0.2"}
    assert proxied().get("/_probe", headers=hdr).json["addr"] == "10.0.0.2"
    assert proxied(2).get("/_probe", headers=hdr).json["addr"] == "198.51.100.7"
    with pytest.raises(ValueError, match="PROXY_FOR_HOPS"):
        proxied(9)  # a wrong hop count fails at start, it is never guessed


# --- backups and restore -------------------------------------------------------------------------
def _sqlite(tmp_path):
    src = tmp_path / "live.db"
    conn = sqlite3.connect(src)
    conn.execute("CREATE TABLE t (v TEXT)")
    conn.execute("INSERT INTO t VALUES ('keep')")
    conn.commit()
    conn.close()
    return src


def test_backup_file_is_600_in_a_700_dir(tmp_path):
    src = _sqlite(tmp_path)
    out_dir = tmp_path / "backups"
    out_dir.mkdir(mode=0o755)
    dest = perform_backup(f"sqlite:///{src}", out_dir / "copy.sqlite")
    assert _mode(dest) == 0o600
    assert _mode(out_dir) == 0o700
    assert not (out_dir / "copy.sqlite.partial").exists()


def test_partial_file_is_600_while_sqlite_writes(tmp_path, monkeypatch):
    src = _sqlite(tmp_path)
    seen = []
    real_connect = sqlite3.connect

    def spy(target, *a, **kw):
        if str(target).endswith(".partial"):
            seen.append(_mode(target))
        return real_connect(target, *a, **kw)

    monkeypatch.setattr(backup_mod.sqlite3, "connect", spy)
    perform_backup(f"sqlite:///{src}", tmp_path / "b" / "x.sqlite")
    assert seen == [0o600]


def test_pg_backup_hides_the_password_and_writes_a_600_partial(tmp_path, monkeypatch):
    calls = []

    def fake_run(cmd, check, env=None):
        dest = Path(cmd[cmd.index("--file") + 1])
        calls.append((cmd, env, _mode(dest), dest.name))
        dest.write_bytes(b"PGDMP")

    monkeypatch.setattr(backup_mod.subprocess, "run", fake_run)
    url = "postgresql+psycopg://hello:s3cret@db.internal:5432/hello"
    dest = perform_backup(url, tmp_path / "bk" / "h.dump")
    cmd, env, mode, name = calls[0]
    assert "s3cret" not in " ".join(cmd)
    assert cmd[-1] == "postgresql://hello@db.internal:5432/hello"
    assert env["PGPASSWORD"] == "s3cret"
    assert mode == 0o600 and name.endswith(".partial")
    assert _mode(dest) == 0o600 and dest.read_bytes() == b"PGDMP"


def test_pg_target_without_password_sets_no_env():
    bare, env = pg_target("postgresql://hello@localhost/hello")
    assert bare == "postgresql://hello@localhost/hello" and env == {}


def test_restore_refuses_staging_and_production_without_allow_env(tmp_path):
    src = _sqlite(tmp_path)
    copy = perform_backup(f"sqlite:///{src}", tmp_path / "b" / "c.sqlite")
    for env_name in ("staging", "production"):
        with pytest.raises(BackupError, match="allow-env"):
            perform_restore(f"sqlite:///{src}", copy, yes=True, env_name=env_name)
        with pytest.raises(BackupError):
            perform_restore(f"sqlite:///{src}", copy, yes=True, env_name=env_name, allow_env="development")
    perform_restore(f"sqlite:///{src}", copy, yes=True, env_name="staging", allow_env="staging")
    perform_restore(f"sqlite:///{src}", copy, yes=True, env_name="development")


def test_restore_cli_refuses_on_staging(tmp_path, monkeypatch):
    src = _sqlite(tmp_path)
    copy = perform_backup(f"sqlite:///{src}", tmp_path / "b" / "c.sqlite")
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{src}", "ENV_NAME": "staging"})
    out = app.test_cli_runner().invoke(args=["restore", str(copy), "--yes"])
    assert out.exit_code != 0 and "allow-env" in out.output


def test_make_restore_needs_confirm_yes():
    text = (ROOT / "Makefile").read_text()
    block = text[text.index("\nrestore:"):]
    block = block[:block.index("\n\n")] if "\n\n" in block else block
    assert 'test "$(CONFIRM)" = yes' in block
    assert "--allow-env" not in block  # make never passes the staging/production override


# --- log redaction -------------------------------------------------------------------------------
def test_formatter_redacts_more_credential_keys():
    fields = {"pgpassword": "a", "smtp_password": "b", "fred_api_key": "c", "remember_token": "d",
              "session": "e", "cookie": "f", "dsn": "postgresql://u:p@h/d", "refresh_token": "g",
              "test_database_url": "h", "auth_token": "i"}
    rec = logging.makeLogRecord({"name": "t", "levelname": "INFO", "msg": "m", "token_id": 7,
                                 "token_prefix": "hdbt_abc", **fields})
    out = json.loads(JsonFormatter().format(rec))
    for key in fields:
        assert out[key] == "[redacted]", key
    assert out["token_id"] == 7 and out["token_prefix"] == "hdbt_abc"


def test_no_dashes_in_new_review_files():
    for rel in ("platform_app/core/static/js/swagger-init.js", "platform_app/core/templates/swagger_ui.html"):
        assert not re.search("[\u2013\u2014]", (ROOT / rel).read_text()), rel
