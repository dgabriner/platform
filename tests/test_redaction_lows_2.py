"""redact_text: Reviewer's Lows on p0-jobs-tick-lows @ 6466426 and redact-url-bound @ 6fc6f64.

Empty username URLs, dash prefixed names that only end in key, a [parameters: block that never
closes on its line, backslash escaped quotes, other Authorization schemes, GitHub tokens, and a
timing check that a quadratic loop cannot pass (1MB inputs, and 10x the input must cost well
under 100x the time)."""
import json
import logging
import sys
import time

import pytest

from platform_app.core.observability import JsonFormatter, redact_text

SECRET = "Zq9xSECRETvalue"
GHP = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


def _clean(line, secret=SECRET):
    out = redact_text(line)
    assert secret not in out, out
    return out


# (a) empty username
@pytest.mark.parametrize("url, want", [
    (f"redis://:{SECRET}@cache:6379/0", "redis://:[redacted]@cache:6379/0"),
    (f"postgresql://:{SECRET}@db/hello", "postgresql://:[redacted]@db/hello"),
    (f"amqp://:pa@{SECRET}@mq/vhost", "amqp://:[redacted]@mq/vhost"),
])
def test_empty_username_url_password_is_hidden(url, want):
    assert _clean(f"connect {url} failed") == f"connect {want} failed"


@pytest.mark.parametrize("line", [
    "redis://cache:6379/0 is up",
    "file:///var/log/app.log rotated",
    "redis://@cache/0 (empty userinfo, no password)",
])
def test_urls_without_a_password_stay_readable(line):
    assert redact_text(line) == line


# (c) a dash prefixed name that only ends in key
@pytest.mark.parametrize("line", [
    "cache: x-cache-key=abc123 hit",
    "headers: x-cache-key: abc123",
    "x-request-key=r1 sort-key=name",
])
def test_dash_names_that_only_end_in_key_are_left_alone(line):
    assert redact_text(line) == line


@pytest.mark.parametrize("name", ["x-api-key", "x-secret-key", "x-access-token"])
def test_dash_names_that_are_secrets_are_hidden(name):
    assert _clean(f"{name}={SECRET} next=1") == f"{name}=[redacted] next=1"


# (d) [parameters: that does not close on its own line
def test_parameters_block_stops_at_the_end_of_its_line():
    text = (f"error in step [parameters: ('{SECRET}', 1)\n"
            "next line has [brackets] and a close]\n"
            "(Background on this error at: https://sqlalche.me/e/20/gkpj)")
    out = _clean(text)
    assert out == ("error in step [parameters: [redacted]]\n"
                   "next line has [brackets] and a close]\n"
                   "(Background on this error at: https://sqlalche.me/e/20/gkpj)")


def test_parameters_block_cut_off_at_the_end_of_the_text_is_hidden():
    assert _clean(f"[SQL: SELECT 1] [parameters: ('{SECRET}'") == "[SQL: SELECT 1] [parameters: [redacted]]"


def test_two_parameters_blocks_on_two_lines():
    text = f"a [parameters: ('{SECRET}',)]\nb [parameters: ('{SECRET}',)]\nc stays"
    assert _clean(text) == "a [parameters: [redacted]]\nb [parameters: [redacted]]\nc stays"


# (e) backslash escaped quotes inside a quoted value
@pytest.mark.parametrize("line, want", [
    (f'payload {{"password": "a\\"{SECRET}", "user": "bob"}}',
     'payload {"password": "[redacted]", "user": "bob"}'),
    (f'payload {{"api_key": "\\"{SECRET}\\"", "n": 1}}', 'payload {"api_key": "[redacted]", "n": 1}'),
    (f"dsn: host=db password='it\\'s {SECRET}' dbname=x", "dsn: host=db password='[redacted]' dbname=x"),
    # An escaped backslash before the quote: the quote closes the value, the rest stays readable.
    (f'env: SMTP_PASSWORD="{SECRET}\\\\" APP_ENV=production', 'env: SMTP_PASSWORD="[redacted]" APP_ENV=production'),
])
def test_escaped_quotes_do_not_end_the_value(line, want):
    out = redact_text(line)
    assert out == want


def test_escaped_quote_json_in_a_real_log_line():
    record = logging.LogRecord("platform.api", logging.WARNING, __file__, 1,
                               json.dumps({"password": f'a"{SECRET}', "user": "bob"}), None, None)
    line = JsonFormatter().format(record)
    assert SECRET not in line and '"user\\": \\"bob\\"' in line


# (f) Authorization schemes other than Bearer and Basic, and GitHub tokens
@pytest.mark.parametrize("line, want", [
    (f"Authorization: token {GHP}", "Authorization: token [redacted]"),
    (f"authorization: Token {SECRET}\nAccept: text/html", "authorization: Token [redacted]\nAccept: text/html"),
    (f"headers {{'Authorization': 'token {SECRET}', 'Accept': 'x'}}",
     "headers {'Authorization': 'token [redacted]', 'Accept': 'x'}"),
    (f'{{"Authorization": "ApiKey {SECRET}"}}', '{"Authorization": "ApiKey [redacted]"}'),
    (f"Proxy-Authorization: Digest {SECRET}", "Proxy-Authorization: Digest [redacted]"),
    (f"Authorization: {SECRET}", "Authorization: [redacted]"),
])
def test_other_authorization_schemes_are_hidden(line, want):
    assert _clean(line, secret=SECRET if SECRET in line else GHP) == want


def test_bearer_and_basic_headers_unchanged():
    assert redact_text(f"Authorization: Bearer {SECRET}") == "Authorization: Bearer [redacted]"
    assert redact_text(f"Authorization: Basic {SECRET}==") == "Authorization: Basic [redacted]"


@pytest.mark.parametrize("token", [GHP, "gho_" + "x" * 36, "github_pat_11ABCDEFG0" + "y" * 40])
def test_github_tokens_anywhere_are_hidden(token):
    out = _clean(f"git fetch failed with token {token} at origin", secret=token)
    assert out == "git fetch failed with token [redacted-token] at origin"


def test_github_token_in_a_traceback():
    try:
        raise RuntimeError(f"Authorization: token {GHP} rejected")
    except RuntimeError:
        record = logging.LogRecord("platform.deploy", logging.ERROR, __file__, 1, "fetch failed",
                                   None, sys.exc_info())
    assert GHP not in JsonFormatter().format(record)


@pytest.mark.parametrize("line", [
    "authorization failed for user 5",
    "token expired, sign in again",
    "the ghp_ prefix marks a GitHub token",
])
def test_prose_stays_readable(line):
    assert redact_text(line) == line


# (b) timing that a quadratic loop cannot pass: 1MB per shape, and 10x the input under 40x the time
UNITS = {
    "letters": "a",
    "schemes": "a://",
    "scheme_user_no_at": "a://a:",
    "empty_user_no_at": "a://:",
    "userinfo_runs": "u:p@",
    "dotted": "a.",
    "password_eq": "password=",
    "password_quote": "password='",
    "escaped_quotes": '\\"',
    "token_colon": "token: ",
    "basic": "Basic ",
    "bearer": "Bearer ",
    "authorization": "Authorization: ",
    "authorization_scheme": "Authorization: a ",
    "github": "ghp_",
    "sql_starts": "[parameters: ",
    "sql_start_brackets": "[parameters: ]x",
    "sql_start_lines": "[parameters: x\n",
    "app_token": "hdb_",
    "reset": "/reset/",
}
PREFIX = {"escaped_quotes": 'password="', "dotted": ""}
SUFFIX = {"dotted": "x://@", "schemes": "@", "scheme_user_no_at": "@", "empty_user_no_at": "@"}


def _shape(name, size):
    unit = UNITS[name]
    return PREFIX.get(name, "") + unit * (size // len(unit)) + SUFFIX.get(name, "")


def _time(text):
    best = None
    for _ in range(2):
        start = time.perf_counter()
        redact_text(text)
        took = time.perf_counter() - start
        best = took if best is None else min(best, took)
    return best


@pytest.mark.parametrize("name", sorted(UNITS))
def test_1mb_adversarial_input_is_linear(name):
    small, big = _shape(name, 100_000), _shape(name, 1_000_000)
    t_small, t_big = _time(small), _time(big)
    assert t_big < 3.0, f"{name}: 1MB took {t_big:.2f}s"
    # Linear code costs about 10x for 10x the input; a quadratic loop costs about 100x. The floor
    # keeps a few millisecond timing from failing on noise.
    assert t_big < max(40 * t_small, 0.5), f"{name}: 100KB {t_small:.3f}s, 1MB {t_big:.3f}s"
