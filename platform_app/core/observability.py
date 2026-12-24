"""Observability: structured JSON logging, request IDs + access logs, error hook + alerts.
(/health lives in core/health.py. /version lives in core/version.py.)

Alerts are pluggable: `alert()` always logs; if ALERT_WEBHOOK_URL is set it also POSTs JSON
(Slack/Discord/any webhook-compatible URL). Register extra sinks with `register_alert_handler`.
"""
import json
import logging
import re
import sys
import threading
import time
import traceback
import urllib.request
import uuid
from datetime import datetime, timezone

from flask import current_app, g, has_request_context, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from platform_app.core.extensions import db
from platform_app.core.version import bp as version_bp

log = logging.getLogger("platform.alerts")
_STD_ATTRS = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}
_alert_handlers = []
_recent_alerts: dict = {}
ALERT_DEDUPE_SECONDS = 60
# Extra field names that are secrets. token_id is an integer id and is not in this set.
_REDACT_KEYS = {
    "password", "secret", "token", "authorization", "api_key", "reset_link",
    "database_url", "csrf_token", "secret_key", "new_password", "current_password",
    # PR #13 review: names that carry a credential but missed the list or the suffixes.
    "pgpassword", "dsn", "url_with_password", "cookie", "set_cookie", "session", "remember_token",
    "x_csrftoken", "x-csrftoken", "private_key", "access_token", "refresh_token", "api_token",
    "plaintext", "smtp_password", "test_database_url",
}
# Any key ending in one of these is a secret too (smtp_password, fred_api_key, auth_token).
_REDACT_SUFFIXES = ("_password", "_secret", "_token", "_api_key", "_database_url")
# A URL password runs to the last @ in its whitespace free run, so u:pa@SECRET@host and
# u:pa/SECRET@host both hide the whole password. The scheme is bounded (32 chars) and the last @
# is found with rfind once per run, so a 100KB line with no @ (or thousands of a://) stays
# linear. A plain regex with an unbounded scheme or (\S+)@ backtracks quadratically, and this
# runs on every log line (Reviewer, p0-jobs-tick-lows @ 7dd2630). The user may be empty
# (redis://:pw@cache), so the userinfo class is * not + (Reviewer Low, redaction-lows-2).
_URL_SCHEME_USER = re.compile(r"\b[a-z][a-z0-9+.-]{0,31}://[^/\s:@]*:", re.I)
_NON_SPACE_RUN = re.compile(r"\S+")
_BEARER = re.compile(r"\b(Bearer\s+)\S+", re.I)
# Any other Authorization scheme (GitHub's "token ghp_x", Digest, ApiKey): keep the header name
# and the scheme word, hide the credential. Header, dict repr and env shapes; the scheme word
# is optional so a bare "Authorization: x" is hidden too.
_AUTH_HEADER = re.compile(
    r"\b((?:proxy-)?authorization['\"]?[ \t]*[=:][ \t]*['\"]?"
    r"(?:[a-z][a-z0-9._~+-]*[ \t]+)?)"
    r"[^\s'\",]+",
    re.I)
# GitHub token shapes (classic ghp_, gho_, ghu_, ghs_, ghr_ and fine grained github_pat_)
# wherever they appear, since the deploy token is one of these.
_GITHUB_TOKEN = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")
# Basic credentials: a base64 style token of 8+ chars with a digit, +, /, = or an inner capital,
# so prose such as "Basic usage:" or "Basic authentication" is left alone. Not re.I on purpose:
# the capital check needs case.
_BASIC = re.compile(
    r"\b((?i:basic)\s+)"
    r"(?=[A-Za-z0-9+/_-]{8,})"
    r"(?=[0-9+/_-]|[A-Za-z0-9+/_-][a-z]*?[A-Z0-9+/=_-])"
    r"[A-Za-z0-9+/_-]+={0,2}")
# name=value secrets: libpq DSNs (password=...), query strings (?api_key=...), env style
# assignments (SECRET_KEY=..., PGPASSWORD=...), header shapes (token: x, X-Api-Key: x), spaces
# around the = (password = x), and JSON or dict reprs ("password": "x"). The name may carry a
# prefix (PG, SMTP_, FRED_, X-). A bare key= only counts as the whole name, so dedupe_key= and
# series_key= stay readable. A quoted value is hidden whole, spaces included, and a quote that
# never closes (a cut off line) hides the rest of that line. A backslash escaped quote inside a
# quoted value ("a\"b") does not end it (Reviewer Low, redaction-lows-2).
_KEY_VALUE = re.compile(
    r"(?<![a-z0-9_-])"
    r"([a-z0-9_-]*?(?:password|passwd|pwd|passphrase|api[_-]?key|secret[_-]?key|private[_-]?key"
    r"|access[_-]?key|token|secret)|key)"
    r"(['\"]?[ \t]*[=:][ \t]*)"
    r"(?:(')(?:[^'\\\n]|\\.)*'?|(\")(?:[^\"\\\n]|\\.)*\"?|[^&\s'\"]+)",
    re.I)
# SQLAlchemy errors print the bound values, which can be a password or a token. The block ends
# at the first ] followed by the Background line, a newline, or the end of the text, and never
# past the end of the line it opened on: a [parameters: with no close on its line hides the rest
# of that line only (Reviewer Low, redaction-lows-2).
_SQL_PARAMS_START = "[parameters: "
_SQL_PARAMS_END = re.compile(r"\](?=\s*(?:\(Background on this error|\n|\Z))")
_APP_TOKEN = re.compile(r"\b(?:hdbt_|hdb_)[A-Za-z0-9_\-]{8,}")
# Paths whose next segment is a secret token (a link that signs someone in or lets them join).
_TOKEN_PATH = re.compile(r"(/(?:reset|invite|brokerage/join|brokerage/pin)/)[^/\s\"'?#]+")


def redacted_path(path: str) -> str:
    """`path` with the token segment of reset, invite, brokerage join and brokerage PIN links hidden."""
    return _TOKEN_PATH.sub(r"\1<redacted>", path or "")

_CSP = (
    "default-src 'self'; base-uri 'self'; frame-ancestors 'none'; object-src 'none'; "
    "form-action 'self'; img-src 'self' data: blob: https:; font-src 'self'; "
    "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self' https:; "
    # MapLibre and ECharts start web workers from blob: URLs. Without these the map tiles
    # fail under CSP (worker-src falls back to child-src, then script-src 'self').
    "worker-src 'self' blob:; child-src 'self' blob:"
)
# Swagger UI and Flask-Admin ship inline scripts. App pages do not.
_CSP_RELAXED = _CSP.replace("script-src 'self'", "script-src 'self' 'unsafe-inline' 'unsafe-eval'")


def _redact_url_run(match):
    run = match.group(0)
    at = run.rfind("@")
    if at < 0:
        return run
    head = _URL_SCHEME_USER.search(run, 0, at)
    if not head or head.end() >= at:
        return run
    return run[:head.end()] + "[redacted]" + run[at:]


def _redact_urls(text: str) -> str:
    if "://" not in text or "@" not in text:
        return text
    return _NON_SPACE_RUN.sub(_redact_url_run, text)


def _redact_key_value(match):
    quote = match.group(3) or match.group(4) or ""
    return f"{match.group(1)}{match.group(2)}{quote}[redacted]{quote}"


def _redact_sql_params(text: str) -> str:
    # Linear: each start searches only to the end of its own line, and the next search begins
    # after that block or that line, so every character is scanned a bounded number of times.
    if _SQL_PARAMS_START not in text:
        return text
    out, pos = [], 0
    while True:
        start = text.find(_SQL_PARAMS_START, pos)
        if start < 0:
            break
        line_end = text.find("\n", start)
        if line_end < 0:
            line_end = len(text)
        end = _SQL_PARAMS_END.search(text, start + len(_SQL_PARAMS_START), line_end)
        out.append(text[pos:start])
        out.append("[parameters: [redacted]]")
        pos = end.end() if end else line_end
    out.append(text[pos:])
    return "".join(out)


def redact_text(text: str) -> str:
    """Strip passwords in URLs, Bearer, Basic and other Authorization credentials, GitHub
    tokens, name=value secrets, SQL bound parameters, app tokens, and reset paths from a log
    line (or a traceback). Every step is linear in the length of the text
    (tests/test_redaction_lows_2.py times 1MB inputs and checks that 10x the input costs well
    under 100x the time)."""
    text = _redact_urls(text)
    text = _BEARER.sub(r"\1[redacted]", text)
    text = _BASIC.sub(r"\1[redacted]", text)
    text = _AUTH_HEADER.sub(r"\1[redacted]", text)
    text = _GITHUB_TOKEN.sub("[redacted-token]", text)
    text = _KEY_VALUE.sub(_redact_key_value, text)
    text = _redact_sql_params(text)
    text = _APP_TOKEN.sub("[redacted-token]", text)
    text = _TOKEN_PATH.sub(r"\1<redacted>", text)
    return text


def _redact_extra(key: str, value):
    lowered = key.lower()
    if lowered in _REDACT_KEYS or lowered.endswith(_REDACT_SUFFIXES):
        return "[redacted]"
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {str(k): _redact_extra(str(k), v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_extra(key, item) for item in value]
    return value


class JsonFormatter(logging.Formatter):
    """One JSON object per line: ts, level, logger, msg, request_id + any `extra=` fields."""

    def format(self, record):
        out = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact_text(record.getMessage()),
        }
        if has_request_context() and "request_id" in g:
            out["request_id"] = g.request_id
        for k, v in record.__dict__.items():
            if k not in _STD_ATTRS and not k.startswith("_"):
                out[k] = _redact_extra(k, v)
        if record.exc_info:
            out["exc"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(out, default=str)


def _apply_security_headers(app, resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    path = request.path if has_request_context() else ""
    relaxed = path.startswith(("/admin", "/docs", "/_swagger-ui", "/swagger-ui"))
    resp.headers.setdefault("Content-Security-Policy", _CSP_RELAXED if relaxed else _CSP)
    if (request.is_secure and app.config.get("ENV_NAME") in ("staging", "production")):
        resp.headers.setdefault("Strict-Transport-Security", "max-age=15552000")
    return resp


def configure_logging(app):
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if app.config.get("LOG_JSON", True)
                         else logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_hello_db", False):
            root.removeHandler(h)
    handler._hello_db = True
    root.addHandler(handler)
    root.setLevel(app.config.get("LOG_LEVEL", "INFO"))
    logging.getLogger("werkzeug").setLevel(logging.WARNING)  # we emit our own access log
    logging.getLogger("apscheduler").setLevel(logging.WARNING)


# --- alerts ---------------------------------------------------------------------------
def register_alert_handler(fn):
    """fn(title: str, payload: dict) -> None. Called for every alert."""
    _alert_handlers.append(fn)
    return fn


def _post_webhook(url, payload):
    try:
        req = urllib.request.Request(url, data=json.dumps(payload, default=str).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=5).close()
    except Exception as exc:  # never let alerting break the app
        logging.getLogger("platform.alerts").warning("alert webhook failed", extra={"error": str(exc)})


def alert(title: str, details: dict | None = None) -> None:
    now = time.monotonic()
    if now - _recent_alerts.get(title, -1e9) < ALERT_DEDUPE_SECONDS:
        return
    _recent_alerts[title] = now
    env = current_app.config.get("ENV_NAME") if current_app else None
    payload = {"text": f"[hello-db/{env}] {title}", "title": title, "env": env,
               "details": details or {}, "ts": datetime.now(timezone.utc).isoformat()}
    log.error("ALERT: %s", title, extra={"alert": payload})
    url = current_app.config.get("ALERT_WEBHOOK_URL") if current_app else None
    if url:
        threading.Thread(target=_post_webhook, args=(url, payload), daemon=True).start()
    for fn in list(_alert_handlers):
        try:
            fn(title, payload)
        except Exception:  # noqa: BLE001
            log.exception("alert handler failed")


# --- request hooks + error hook -------------------------------------------------------
def init_observability(app):
    configure_logging(app)
    from platform_app.core.health import bp as health_bp
    app.register_blueprint(health_bp)
    app.register_blueprint(version_bp)
    access = logging.getLogger("platform.access")

    @app.before_request
    def _start():
        g.request_id = (request.headers.get("X-Request-ID") or uuid.uuid4().hex)[:64]
        g._t0 = time.perf_counter()

    @app.after_request
    def _finish(resp):
        resp.headers["X-Request-ID"] = g.get("request_id", "")
        if not request.path.startswith(("/static/", "/_swagger-ui/", "/admin/static/")):
            from flask_login import current_user
            from platform_app.core.auth.tokens import current_token
            bot = bool(getattr(current_user, "is_service_account", False))
            tok = current_token()
            path = redacted_path(request.path)
            extra = {
                "method": request.method, "path": path, "status": resp.status_code,
                "duration_ms": round((time.perf_counter() - g.get("_t0", time.perf_counter())) * 1000, 2),
                "user_id": getattr(current_user, "id", None) if current_user and not bot else None,
                "ip": request.remote_addr}
            if bot:
                extra["service_account_id"] = current_user.id
            if tok is not None:  # never the token itself
                extra["token_id"] = tok.id
            access.info("request", extra=extra)
        return _apply_security_headers(app, resp)

    @app.errorhandler(Exception)
    def _unhandled(exc):
        if isinstance(exc, HTTPException):
            return exc
        db.session.rollback()
        logging.getLogger("platform.errors").exception(
            "unhandled exception", extra={"path": redacted_path(request.path), "method": request.method})
        alert(f"500 on {request.method} {redacted_path(request.path)}: {type(exc).__name__}",
              {"error": str(exc), "request_id": g.get("request_id"),
               "trace": traceback.format_exc(limit=8)})
        if request.path.startswith("/api/"):
            return jsonify(code=500, status="Internal Server Error",
                           message="Something went wrong", request_id=g.get("request_id")), 500
        return render_template(
            "error.html", code=500, title="Something went wrong",
            message="The page could not be loaded.",
            hint=f"Reference: {g.get('request_id')}"), 500
