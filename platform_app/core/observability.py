"""Observability: structured JSON logging, request IDs + access logs, error hook + alerts.
(/health lives in core/health.py.)

Alerts are pluggable: `alert()` always logs; if ALERT_WEBHOOK_URL is set it also POSTs JSON
(Slack/Discord/any webhook-compatible URL). Register extra sinks with `register_alert_handler`.
"""
import json
import logging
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

log = logging.getLogger("platform.alerts")
_STD_ATTRS = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}
_alert_handlers = []
_recent_alerts: dict = {}
ALERT_DEDUPE_SECONDS = 60


class JsonFormatter(logging.Formatter):
    """One JSON object per line: ts, level, logger, msg, request_id + any `extra=` fields."""

    def format(self, record):
        out = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if has_request_context() and "request_id" in g:
            out["request_id"] = g.request_id
        for k, v in record.__dict__.items():
            if k not in _STD_ATTRS and not k.startswith("_"):
                out[k] = v
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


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
            path = request.path
            if path.startswith("/invite/") and len(path) > len("/invite/"):
                path = "/invite/<redacted>"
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
        return resp

    @app.errorhandler(Exception)
    def _unhandled(exc):
        if isinstance(exc, HTTPException):
            return exc
        db.session.rollback()
        logging.getLogger("platform.errors").exception(
            "unhandled exception", extra={"path": request.path, "method": request.method})
        alert(f"500 on {request.method} {request.path}: {type(exc).__name__}",
              {"error": str(exc), "request_id": g.get("request_id"),
               "trace": traceback.format_exc(limit=8)})
        if request.path.startswith("/api/"):
            return jsonify(code=500, status="Internal Server Error",
                           message="Something went wrong", request_id=g.get("request_id")), 500
        return render_template("error.html", code=500, title="Something went wrong",
                               message=f"Reference: {g.get('request_id')}"), 500
