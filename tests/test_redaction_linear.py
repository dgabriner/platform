"""redact_text URL step: linear on 100KB adversarial input, and the password runs to the last @.

The live e7d283b pattern backtracked quadratically (Handoff timed 20KB at 1.5s on the live site;
Reviewer timed 100KB of letters at 39s), and redact_text runs inside JsonFormatter on every log
line. Ported from p0-jobs-tick-lows @ 6466426 (Reviewer M3 on 7dd2630)."""
import json
import logging
import time

import pytest

from platform_app.core.observability import JsonFormatter, redact_text

SECRET = "Zq9xSECRETvalue"


def _clean(line):
    out = redact_text(line)
    assert SECRET not in out, out
    return out


def test_url_password_plain():
    assert _clean(f"postgresql://hello:{SECRET}@db/hello") == "postgresql://hello:[redacted]@db/hello"


def test_url_password_with_a_slash():
    assert _clean(f"postgresql://u:pa/{SECRET}@host/db") == "postgresql://u:[redacted]@host/db"


def test_url_password_with_at_signs():
    out = _clean(f"postgresql://hello:pa@{SECRET}@db.local:5432/hello")
    assert out == "postgresql://hello:[redacted]@db.local:5432/hello"


def test_url_password_with_slash_and_at_signs():
    out = _clean(f"redis://u:a/b@{SECRET}/c@cache.local:6379/0 failed")
    assert out == "redis://u:[redacted]@cache.local:6379/0 failed"


def test_two_urls_on_one_line():
    out = _clean(f"from postgresql://a:{SECRET}@h1/db to mysql+pymysql://b:{SECRET}@h2/db")
    assert out == "from postgresql://a:[redacted]@h1/db to mysql+pymysql://b:[redacted]@h2/db"


@pytest.mark.parametrize("line", [
    "GET https://example.com/path?x=1 200",
    "mailto: someone@example.com wrote",
    "postgresql://hello@db/hello (no password)",
    "jobs tick: refreshes=0 nightly=queued alerts=queued ran=2 errors=none",
])
def test_lines_without_a_url_password_are_left_alone(line):
    assert redact_text(line) == line


def test_other_steps_unchanged():
    out = redact_text("Authorization: Bearer abc.def hdb_ABCDEFGH12345 /reset/tok123 done")
    assert out == "Authorization: Bearer [redacted] [redacted-token] /reset/<redacted> done"


def test_json_log_line_redacts_url_password():
    record = logging.LogRecord("platform.db", logging.ERROR, __file__, 1,
                               f"connect failed postgresql://u:pa/{SECRET}@h/db", None, None)
    line = JsonFormatter().format(record)
    assert SECRET not in line and "postgresql://u:[redacted]@h/db" in json.loads(line)["msg"]


ADVERSARIAL = {
    "letters": "a" * 100_000,
    "schemes": "a://" * 25_000,
    "scheme_user_no_at": "a://a:" * 16_666,
    "at_then_scheme_users": "@" + "a://a:" * 16_666,
    "dotted_run_with_scheme_and_at": "a." * 49_990 + "x://@",
    "dotted_scheme_long_host": "a." * 10 + "a://" + "b" * 100_000 + "@",
    "userinfo_runs": "u:p@" * 25_000,
    "letters_then_at": "a" * 100_000 + "://u:p@",
}


@pytest.mark.parametrize("name", sorted(ADVERSARIAL))
def test_100kb_adversarial_input_is_linear(name):
    text = ADVERSARIAL[name]
    assert len(text) >= 90_000
    start = time.perf_counter()
    redact_text(text)
    assert time.perf_counter() - start < 1.0
