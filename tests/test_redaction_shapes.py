"""redact_text: one test per secret shape that can reach a log line or a traceback.

`flask jobs tick` sends a crashed step's redacted traceback out by cron mail, so every shape
here leaves the box if the pattern for it breaks (Reviewer, p0-jobs-tick-lows @ 0135961)."""
import json
import logging
import sys

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from platform_app.core.observability import JsonFormatter, redact_text

SECRET = "Zq9xSECRETvalue"


def _clean(line):
    out = redact_text(line)
    assert SECRET not in out, out
    return out


def test_libpq_dsn_password():
    out = _clean(f"connection failed: host=db.local port=5432 user=hello password={SECRET} dbname=x")
    assert "password=[redacted]" in out and "host=db.local" in out and "dbname=x" in out


def test_libpq_dsn_quoted_password():
    out = _clean(f"dsn: host=db password='{SECRET}' dbname=x")
    assert "password='[redacted]'" in out


@pytest.mark.parametrize("name", ["api_key", "apikey", "api-key", "token", "secret", "key", "pwd",
                                  "passwd", "access_token", "fred_api_key"])
def test_query_string_keys(name):
    out = _clean(f"GET https://api.example.com/series?{name}={SECRET}&series_id=DGS10 failed")
    assert f"{name}=[redacted]" in out and "series_id=DGS10" in out


def test_basic_auth_header():
    out = _clean(f"headers: {{'Authorization': 'Basic {SECRET}=='}}")
    assert "Basic [redacted]" in out


def test_bearer_header_still_redacted():
    assert "Bearer [redacted]" in _clean(f"Authorization: Bearer {SECRET}")


def test_url_password_with_at_signs():
    out = _clean(f"postgresql://hello:pa@{SECRET}@db.local:5432/hello")
    assert out == "postgresql://hello:[redacted]@db.local:5432/hello"


def test_url_password_plain_still_redacted():
    assert _clean(f"postgresql://hello:{SECRET}@db/hello") == "postgresql://hello:[redacted]@db/hello"


@pytest.mark.parametrize("name", ["SECRET_KEY", "PGPASSWORD", "SMTP_PASSWORD", "FRED_API_KEY"])
def test_env_style_assignments(name):
    out = _clean(f"env: {name}={SECRET} APP_ENV=production")
    assert f"{name}=[redacted]" in out and "APP_ENV=production" in out


def test_sqlalchemy_parameters_block():
    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        conn.execute(text("CREATE TABLE u (name TEXT UNIQUE)"))
        conn.execute(text("INSERT INTO u VALUES (:n)"), {"n": SECRET})
        with pytest.raises(IntegrityError) as caught:
            conn.execute(text("INSERT INTO u VALUES (:n)"), {"n": SECRET})
    message = str(caught.value)
    assert SECRET in message and "[parameters: " in message  # the shape is real
    out = _clean(message)
    assert "[parameters: [redacted]]" in out and "[SQL: INSERT INTO u VALUES (?)]" in out
    assert "Background on this error" in out


def test_json_log_redacts_a_traceback_with_these_shapes():
    try:
        raise RuntimeError(f"connect password={SECRET} via postgresql://u:pa@{SECRET}@h/db "
                           f"with Basic {SECRET} and PGPASSWORD={SECRET}")
    except RuntimeError:
        record = logging.LogRecord("platform.jobs", logging.ERROR, __file__, 1, "jobs tick step failed",
                                   None, sys.exc_info())
    line = JsonFormatter().format(record)
    out = json.loads(line)
    assert SECRET not in line and out["msg"] == "jobs tick step failed"
    assert "password=[redacted]" in out["exc"] and "PGPASSWORD=[redacted]" in out["exc"]


def test_plain_text_is_left_alone():
    line = "jobs tick: refreshes=0 nightly=queued alerts=queued ran=2 errors=none"
    assert redact_text(line) == line
