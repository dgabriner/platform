import json
import logging

import pytest

from platform_app.core import observability
from platform_app.core.observability import JsonFormatter


@pytest.fixture(autouse=True)
def _reset_alerts():
    observability._recent_alerts.clear()
    observability._alert_handlers.clear()
    yield
    observability._alert_handlers.clear()


def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json
    assert body["status"] == "ok" and body["checks"]["database"]["status"] == "ok"
    assert "queued" in body["checks"]["jobs"]
    assert client.get("/health/live").json == {"status": "ok"}


def test_health_reports_db_failure(client, monkeypatch, db):
    def boom(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(db.session, "execute", boom)
    r = client.get("/health")
    assert r.status_code == 503 and r.json["checks"]["database"]["status"] == "error"


def test_health_db_failure_does_not_leak_driver_detail(client, monkeypatch, db, caplog):
    """C6b: /health is public, so a DB error shows a generic message; the detail is only logged."""
    detail = 'connection to server at "dpg-internal-host.oregon-postgres.render.com" failed: user "hello"'

    def boom(*a, **k):
        raise RuntimeError(detail + "\nsecond line")
    monkeypatch.setattr(db.session, "execute", boom)
    with caplog.at_level(logging.WARNING, logger="platform.health"):
        r = client.get("/health")
    assert r.status_code == 503
    assert r.json["checks"]["database"] == {"status": "error", "error": "database unavailable"}
    body = r.get_data(as_text=True)
    for leak in ("dpg-internal-host", "render.com", 'user "hello"', "RuntimeError"):
        assert leak not in body, f"/health leaked {leak!r}"
    rec = next(x for x in caplog.records if x.name == "platform.health")
    assert rec.error == detail and rec.error_type == "RuntimeError"


def test_request_id_header(client):
    assert client.get("/health", headers={"X-Request-ID": "abc123"}).headers["X-Request-ID"] == "abc123"
    assert len(client.get("/health").headers["X-Request-ID"]) == 32


def test_json_formatter_includes_extras():
    rec = logging.makeLogRecord({"name": "t", "levelname": "INFO", "msg": "hello %s", "args": ("x",),
                                 "user_id": 5})
    out = json.loads(JsonFormatter().format(rec))
    assert out["msg"] == "hello x" and out["user_id"] == 5 and out["level"] == "INFO"


def _add_boom(app):
    @app.get("/api/v1/boom")
    def api_boom():
        raise ValueError("kaboom")

    @app.get("/boom")
    def page_boom():
        raise ValueError("kaboom")


def test_error_hook_logs_and_alerts(app, client):
    seen = []
    observability.register_alert_handler(lambda title, payload: seen.append(payload))
    _add_boom(app)
    r = client.get("/api/v1/boom")
    assert r.status_code == 500 and r.json["request_id"]
    assert seen and "ValueError" in seen[0]["title"] and seen[0]["details"]["error"] == "kaboom"
    r = client.get("/boom")
    assert r.status_code == 500 and b"Something went wrong" in r.data


def test_alert_webhook_posts_when_configured(app, monkeypatch):
    calls = []
    monkeypatch.setattr(observability, "_post_webhook", lambda url, payload: calls.append((url, payload)))

    class SyncThread:
        def __init__(self, target, args, daemon):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(observability.threading, "Thread", SyncThread)
    app.config["ALERT_WEBHOOK_URL"] = "https://hooks.example.invalid/x"
    observability.alert("test alert", {"a": 1})
    observability.alert("test alert", {"a": 1})  # deduped within 60s
    assert len(calls) == 1 and calls[0][1]["details"] == {"a": 1}


def test_alert_without_webhook_is_log_only(app, monkeypatch):
    called = []
    monkeypatch.setattr(observability, "_post_webhook", lambda *a: called.append(a))
    app.config["ALERT_WEBHOOK_URL"] = None
    observability.alert("log only")
    assert called == []
