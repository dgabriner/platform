"""redact_text: one test per secret shape that can reach a log line or a traceback.

`flask jobs tick` sends a crashed step's redacted traceback out by cron mail, so every shape
here leaves the box if the pattern for it breaks (Reviewer, p0-jobs-tick-lows @ 0135961)."""
import json
import logging
import sys
import time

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


# Round 3 (Reviewer CHANGES NEEDED on 7dd2630): quoted values with spaces, / in a URL password,
# the low shapes, over-redaction, and 100KB timing for every pattern.
@pytest.mark.parametrize("line", [
    f"dsn: host=db password='quoted with {SECRET} spaces' dbname=x",
    f'env: SMTP_PASSWORD="two {SECRET}" APP_ENV=production',
])
def test_quoted_value_with_spaces_is_hidden_whole(line):
    out = _clean(line)
    assert "spaces" not in out and "two " not in out
    assert ("dbname=x" in out) or ("APP_ENV=production" in out)
    assert "='[redacted]'" in out or '="[redacted]"' in out


def test_quote_that_never_closes_hides_the_rest_of_the_line():
    out = _clean(f"dsn: password='cut off {SECRET}\nnext line stays")
    assert out == "dsn: password='[redacted]'\nnext line stays"


def test_url_password_with_a_slash():
    out = _clean(f"postgresql://u:pa/{SECRET}@host/db")
    assert out == "postgresql://u:[redacted]@host/db"


def test_url_password_with_slash_and_at_signs():
    out = _clean(f"redis://u:a/b@{SECRET}/c@cache.local:6379/0 failed")
    assert out == "redis://u:[redacted]@cache.local:6379/0 failed"


def test_json_password_in_message_text():
    out = _clean(f'payload {{"password": "{SECRET}", "user": "bob"}}')
    assert out == 'payload {"password": "[redacted]", "user": "bob"}'


def test_dict_repr_api_key_in_message_text():
    assert _clean(f"kwargs {{'api_key': '{SECRET}'}}") == "kwargs {'api_key': '[redacted]'}"


@pytest.mark.parametrize("header", ["token", "X-Api-Key", "x-api-key", "X-Auth-Token"])
def test_header_shapes(header):
    out = _clean(f"request headers: {header}: {SECRET}\nAccept: text/html")
    assert f"{header}: [redacted]" in out and "Accept: text/html" in out


@pytest.mark.parametrize("sep", [" = ", " =", "= ", "\t=\t"])
def test_spaces_around_the_equals(sep):
    out = _clean(f"config password{sep}{SECRET} next=1")
    assert f"password{sep}[redacted]" in out and "next=1" in out


def test_passphrase():
    assert _clean(f"ssh-add passphrase={SECRET} ok") == "ssh-add passphrase=[redacted] ok"


@pytest.mark.parametrize("name", ["key", "api_key", "SECRET_KEY", "FRED_API_KEY", "private_key"])
def test_key_names_still_hidden(name):
    assert _clean(f"{name}={SECRET} x=1") == f"{name}=[redacted] x=1"


@pytest.mark.parametrize("line", [
    "jobs: dedupe_key=refresh:fred:DGS10 queued",
    "series_key=DGS10 observations=12",
    "cache_key=abc monkey=banana token_id=5",
])
def test_names_that_only_end_in_key_are_left_alone(line):
    assert redact_text(line) == line


@pytest.mark.parametrize("line", ["Basic usage: flask jobs tick", "Basic authentication failed",
                                  "Basic Configuration missing"])
def test_basic_prose_is_left_alone(line):
    assert redact_text(line) == line


def test_basic_credential_without_digits_still_hidden():
    # base64("user:pass") has no digit and no =; the inner capitals mark it as a token.
    assert redact_text("Authorization: Basic dXNlcjpwYXNz") == "Authorization: Basic [redacted]"


ADVERSARIAL = {
    "letters": "a" * 100_000,
    "schemes": "a://" * 25_000,
    "scheme_user_no_at": "a://a:" * 16_666,
    "at_then_scheme_users": "@" + "a://a:" * 16_666,
    "dotted_run_with_scheme_and_at": "a." * 49_990 + "x://@",
    "dotted_scheme_long_host": "a." * 10 + "a://" + "b" * 100_000 + "@",
    "userinfo_runs": "u:p@" * 25_000,
    "password_eq": "password=" * 10_000,
    "password_quote": "password='" * 10_000,
    "password_open_quote": "password='" + "a" * 100_000,
    "password_spaces": "password" + " " * 100_000,
    "token_colon": "token: " * 14_285,
    "name_runs": "a." * 50_000,
    "basic": "Basic " * 16_666,
    "basic_lower": "Basic " + "a" * 100_000,
    "bearer": "Bearer " * 14_285,
    "sql_starts": "[parameters: " * 7_692,
    "sql_brackets": "[parameters: " + "]x" * 50_000,
    "sql_start_brackets": "[parameters: ]x" * 7_142,
    "app_token": "hdb_" * 25_000,
    "reset": "/reset/" * 14_285,
}


@pytest.mark.parametrize("name", sorted(ADVERSARIAL))
def test_100kb_adversarial_input_is_linear(name):
    # redact_text runs inside JsonFormatter on every log line, so a quadratic pattern turns one
    # long line into a stalled worker. Reviewer timed the 0135961 URL pattern at 39s on 100KB.
    text = ADVERSARIAL[name]
    assert len(text) >= 90_000
    start = time.perf_counter()
    redact_text(text)
    assert time.perf_counter() - start < 1.0
