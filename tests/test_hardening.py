"""Security hardening: CSRF on cookie calls, headers, password hashing, reset logs, admin gate."""
import importlib
import json
import logging
import re
from pathlib import Path

from platform_app.core.models import User
from platform_app.core.observability import JsonFormatter, redact_text


def test_password_hash_uses_configured_scrypt(app, db):
    user = User(email="hash@test.local", name="Hash")
    user.set_password("password123")
    db.session.add(user)
    db.session.commit()
    assert user.password_hash.startswith("scrypt:32768:8:1$")
    assert len(user.password_hash) < 255
    assert user.check_password("password123")
    assert not user.check_password("nope")
    # an older hash still verifies
    from werkzeug.security import generate_password_hash
    user.password_hash = generate_password_hash("legacy-pass", method="pbkdf2:sha256:600000")
    db.session.commit()
    assert user.check_password("legacy-pass")


def test_staging_cookies_default_secure(monkeypatch):
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
    monkeypatch.delenv("LOG_JSON", raising=False)
    from platform_app.core import config as config_module
    reloaded = importlib.reload(config_module)
    assert reloaded.StagingConfig.SESSION_COOKIE_SECURE is True
    assert reloaded.StagingConfig.REMEMBER_COOKIE_SECURE is True
    assert reloaded.ProductionConfig.SESSION_COOKIE_SECURE is True
    assert reloaded.ProductionConfig.REMEMBER_COOKIE_SECURE is True
    assert reloaded.DevelopmentConfig.SESSION_COOKIE_SECURE is False
    assert reloaded.BaseConfig.SESSION_COOKIE_HTTPONLY is True
    assert reloaded.BaseConfig.SESSION_COOKIE_SAMESITE == "Lax"
    assert reloaded.BaseConfig.REMEMBER_COOKIE_HTTPONLY is True
    assert reloaded.BaseConfig.REMEMBER_COOKIE_SAMESITE == "Lax"
    assert reloaded.BaseConfig.LOG_JSON is True
    assert reloaded.BaseConfig.PASSWORD_HASH_METHOD == "scrypt:32768:8:1"


def test_security_headers_on_pages(client):
    r = client.get("/login")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in r.headers["Permissions-Policy"]
    csp = r.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "object-src 'none'" in csp
    assert "script-src 'self'" in csp
    assert "unsafe-eval" not in csp
    assert "Strict-Transport-Security" not in r.headers


def test_invite_page_keeps_no_referrer(client):
    r = client.get("/invite/not-a-real-token")
    assert r.headers["Referrer-Policy"] == "no-referrer"


def test_hsts_only_on_https_production(app, client):
    app.config["ENV_NAME"] = "production"
    secure = client.get("/login", base_url="https://example.test")
    assert secure.headers["Strict-Transport-Security"].startswith("max-age=")
    plain = client.get("/login")
    assert "Strict-Transport-Security" not in plain.headers
    app.config["ENV_NAME"] = "testing"


def test_docs_csp_allows_admin_inline_scripts(client):
    r = client.get("/docs")
    assert "unsafe-inline" in r.headers["Content-Security-Policy"]


def test_cookie_json_post_requires_csrf(app, client, member, login):
    login(member)
    app.config["CSRF_ENABLED"] = True
    blocked = client.post("/api/v1/greetings", json={"name": "A", "message": "B"})
    assert blocked.status_code == 400
    assert b"CSRF" in blocked.data
    page = client.get("/dashboard")
    token = re.search(r'name="csrf-token" content="([^"]+)"', page.data.decode()).group(1)
    ok = client.post("/api/v1/greetings", json={"name": "A", "message": "B"},
                     headers={"X-CSRFToken": token})
    assert ok.status_code == 201
    app.config["CSRF_ENABLED"] = False


def test_bearer_and_cookieless_api_skip_csrf(app, member):
    app.config["CSRF_ENABLED"] = True
    fresh = app.test_client()
    issued = fresh.post("/api/v1/auth/token", json={"email": member.email, "password": "password123"})
    assert issued.status_code == 201
    token = issued.json["token"]
    created = fresh.post("/api/v1/greetings", json={"name": "Tok", "message": "via bearer"},
                         headers={"Authorization": f"Bearer {token}"})
    assert created.status_code == 201
    app.config["CSRF_ENABLED"] = False


def test_reset_link_is_not_in_the_json_log(app, client, member, caplog, capsys):
    with caplog.at_level(logging.INFO, logger="platform.auth"):
        r = client.post("/forgot", data={"email": member.email})
    assert r.status_code == 302
    text = " ".join(rec.getMessage() for rec in caplog.records)
    formatted = " ".join(JsonFormatter().format(rec) for rec in caplog.records)
    printed = capsys.readouterr().out
    assert "reset/" not in text
    assert "reset/" not in formatted
    # testing prints the link for the local reset flow; the JSON log stays clean
    assert "[password-reset]" in printed and "/reset/" in printed


def test_development_prints_reset_link_outside_the_json_log(app, client, member, caplog, capsys):
    app.config["ENV_NAME"] = "development"
    with caplog.at_level(logging.INFO, logger="platform.auth"):
        client.post("/forgot", data={"email": member.email})
    printed = capsys.readouterr().out
    assert "[password-reset]" in printed and "/reset/" in printed
    formatted = " ".join(JsonFormatter().format(rec) for rec in caplog.records)
    assert "/reset/" not in formatted
    app.config["ENV_NAME"] = "testing"


def test_forgot_password_is_rate_limited(client, member, monkeypatch):
    from platform_app.core.auth import rate_limit as pw_limit
    pw_limit.reset_password_failures()
    monkeypatch.setattr(pw_limit, "FAIL_LIMIT", 2)
    monkeypatch.setattr(pw_limit, "FAIL_WINDOW_SECONDS", 60.0)
    assert client.post("/forgot", data={"email": member.email}).status_code == 302
    assert client.post("/forgot", data={"email": member.email}).status_code == 302
    blocked = client.post("/forgot", data={"email": member.email})
    assert blocked.status_code == 429
    assert b"Too many attempts" in blocked.data
    # the same bucket locks the login form
    assert client.post("/login", data={"email": member.email, "password": "password123"}).status_code == 429
    pw_limit.reset_password_failures()


def test_json_formatter_redacts_secrets():
    rec = logging.makeLogRecord({
        "name": "t", "levelname": "INFO",
        "msg": "connect postgresql://hello:s3cret@db.internal/hello Bearer hdbt_abcdefghij",
        "password": "hunter2", "user_id": 5,
        "alert": {"reset_link": "https://x/reset/abc", "note": "ok"},
    })
    out = json.loads(JsonFormatter().format(rec))
    assert out["password"] == "[redacted]"
    assert out["user_id"] == 5
    assert "s3cret" not in out["msg"]
    assert "hdbt_abcdefghij" not in out["msg"]
    assert out["alert"]["reset_link"] == "[redacted]"
    assert out["alert"]["note"] == "ok"
    assert "s3cret" not in redact_text("postgresql://hello:s3cret@db/hello")


def test_access_log_redacts_reset_path(client, caplog):
    with caplog.at_level(logging.INFO, logger="platform.access"):
        client.get("/reset/not-a-real-token")
    paths = [getattr(rec, "path", "") for rec in caplog.records]
    assert "/reset/<redacted>" in paths
    assert not any("not-a-real-token" in p for p in paths)


def test_admin_denied_for_workspace_admin(client, login, admin_user):
    login(admin_user)
    assert client.get("/admin/").status_code == 403
    page = client.get("/admin/").data.decode().lower()
    assert "not allowed" in page or "owner-only" in page


def test_every_admin_view_overrides_open_access(app):
    from flask_admin.base import BaseView
    admins = app.extensions["admin"]
    admin = admins[0] if isinstance(admins, list) else admins
    checked = 0
    for view in admin._views:
        assert type(view).is_accessible is not BaseView.is_accessible
        checked += 1
    assert checked >= 3


def test_status_page_is_friendly_and_health_stays_json(client):
    page = client.get("/status")
    assert page.status_code == 200
    assert b"The database is reachable." in page.data
    assert b"text/html" in page.content_type.encode()
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json["status"] == "ok"
    assert health.json["checks"]["database"]["status"] == "ok"


def test_missing_page_is_friendly(client):
    r = client.get("/no-such-page-here")
    assert r.status_code == 404
    body = r.data.decode()
    assert "Not Found" in body and "Check the address" in body
    assert "Service status" in body
    assert "Traceback" not in body


_INLINE_HANDLER = re.compile(r"(?<![\w:-])on[a-z]+\s*=", re.I)
_JS_URL = re.compile(r"javascript\s*:", re.I)


def _app_templates():
    root = Path(__file__).resolve().parents[1] / "platform_app"
    for path in sorted(root.rglob("*.html")):
        posix = path.as_posix()
        if "templates/admin" in posix or "/templates/" not in posix:
            continue  # Flask-Admin ships its own; fixtures are not served pages
        yield root, path


def test_app_templates_have_no_inline_scripts():
    """App pages use script-src 'self'. Inline scripts belong in core/static/js."""
    bad = []
    for root, path in _app_templates():
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            stripped = line.strip().lower()
            if stripped.startswith("<script") and "src=" not in stripped:
                bad.append(f"{path.relative_to(root)}:{lineno}")
    assert bad == []


def test_app_templates_have_no_inline_handlers_or_javascript_links():
    """CSP blocks onclick=/onchange= handlers and javascript: URLs. Use data-* hooks in ui.js."""
    bad = []
    for root, path in _app_templates():
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            if _INLINE_HANDLER.search(line) or _JS_URL.search(line):
                bad.append(f"{path.relative_to(root)}:{lineno}: {line.strip()[:80]}")
    assert bad == []


def test_inline_check_catches_what_it_should():
    for line in ('<a onclick="x()">', '<select onchange="this.form.submit()">', "<body ONLOAD='go()'>",
                 '<a href="javascript:window.print()">', '<a href="JavaScript :void(0)">'):
        assert _INLINE_HANDLER.search(line) or _JS_URL.search(line), line
    for line in ('<button hx-on:click="x">', '<div data-online="1">', '<a href="/print">',
                 '<p class="note">month only</p>', 'hx-confirm="Delete this?"'):
        assert not (_INLINE_HANDLER.search(line) or _JS_URL.search(line)), line


def test_csp_allows_blob_workers_for_maps_and_charts(client):
    csp = client.get("/login").headers["Content-Security-Policy"]
    assert "worker-src 'self' blob:" in csp
    assert "child-src 'self' blob:" in csp
    assert "script-src 'self';" in csp


def test_print_links_use_data_print():
    js = (Path(__file__).resolve().parents[1] / "platform_app/core/static/js/ui.js").read_text()
    assert "[data-print]" in js and "window.print()" in js


def test_error_page_hides_exception_text(app, client):
    @app.get("/boom-page")
    def boom_page():
        raise RuntimeError("secret-token-value")

    r = client.get("/boom-page")
    assert r.status_code == 500
    assert b"Something went wrong" in r.data
    assert b"secret-token-value" not in r.data
    assert b"Reference:" in r.data
