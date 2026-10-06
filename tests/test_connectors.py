"""Connector framework: registry, rate limiter, HTTP retries and backoff (offline)."""
import pytest

from platform_app.core.connectors import (
    CONNECTORS, Connector, ConnectorError, NotConfigured, RateLimit, RateLimiter, RetryableError,
    enabled_connectors, get_connector, register,
)
from platform_app.core.connectors.http import HttpClient, NetworkDisabled
from platform_app.core.connectors.testing import FakeTransport


class Dummy(Connector):
    name = "dummy_test"
    env_key = "DUMMY_TEST_KEY"
    base_url = "https://example.invalid"


@pytest.fixture()
def dummy():
    register(Dummy)
    yield Dummy
    CONNECTORS.pop("dummy_test", None)


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_rate_limiter_waits_when_window_is_full():
    clock = FakeClock()
    lim = RateLimiter(RateLimit(3, 10), clock=clock, sleep=clock.sleep)
    assert [lim.acquire() for _ in range(3)] == [0, 0, 0]
    assert lim.acquire() == pytest.approx(10)   # 4th call waits for the first to age out
    clock.t += 3
    assert lim.acquire() == 0   # window has room again
    assert str(RateLimit(120, 60)) == "120 per 60s"


def test_register_and_lookup(app, dummy):
    assert "dummy_test" in enabled_connectors()
    c = get_connector("dummy_test", {"DUMMY_TEST_KEY": "  "})
    assert not c.is_configured()
    with pytest.raises(NotConfigured, match="set DUMMY_TEST_KEY"):
        c.require_configured()
    c = get_connector("dummy_test", {"DUMMY_TEST_KEY": "s3cret"})
    assert c.is_configured() and c.status()["configured"] is True
    assert "s3cret" not in str(c.status())
    assert c.redact("https://x/?api_key=s3cret") == "https://x/?api_key=***"
    with pytest.raises(KeyError, match="Unknown connector"):
        get_connector("nope")


def test_register_rejects_name_clash_and_non_connectors(dummy):
    class Other(Connector):
        name = "dummy_test"
    Other.__module__ = "somewhere.else"
    with pytest.raises(ValueError, match="already used"):
        register(Other)
    with pytest.raises(TypeError):
        register(object)


def test_client_retries_429_and_5xx_with_backoff(app, dummy):
    fake = FakeTransport()
    fake.add("/x", status=429, headers={"retry-after": "7"}, times=1)
    fake.add("/x", status=503, times=2)
    fake.add("/x", json_body={"ok": True})
    client = HttpClient(Dummy({}), transport=fake, sleep=fake.sleep, max_retries=3)
    assert client.get_json("https://example.invalid/x") == (200, {"ok": True})
    assert client.requests == 4
    assert fake.sleeps == [7.0, 2.0, 4.0]   # Retry-After honoured, then exponential


def test_client_gives_up_after_max_retries(app, dummy):
    fake = FakeTransport().add("/x", status=500)
    client = HttpClient(Dummy({"DUMMY_TEST_KEY": "k123"}), transport=fake, sleep=fake.sleep, max_retries=2)
    with pytest.raises(RetryableError, match="after 3 attempt") as exc:
        client.get("https://example.invalid/x", {"api_key": "k123"})
    assert "k123" not in str(exc.value)
    assert len(fake.calls) == 3 and fake.sleeps == [1.0, 2.0]


def test_client_does_not_retry_client_errors(app, dummy):
    fake = FakeTransport().add("/x", status=400, json_body={"error": "bad"})
    client = HttpClient(Dummy({}), transport=fake, sleep=fake.sleep)
    assert client.get_json("https://example.invalid/x")[0] == 400
    assert len(fake.calls) == 1 and fake.sleeps == []
    fake.add("/html", body=b"<html>")
    with pytest.raises(ConnectorError, match="not JSON"):
        client.get_json("https://example.invalid/html")


def test_network_is_disabled_in_tests(app, dummy):
    assert app.config["CONNECTOR_ALLOW_NETWORK"] is False
    with pytest.raises(NetworkDisabled):
        HttpClient(Dummy({})).get("https://example.invalid/x")


def test_unrecorded_request_fails_loudly(app, dummy):
    app.extensions["connector_transport"] = FakeTransport()
    with pytest.raises(AssertionError, match="no recorded response"):
        HttpClient(Dummy({})).get("https://example.invalid/x")


ODD_KEY = "k+y/1 2&x=%z"   # characters that urllib.parse.quote / quote_plus rewrite


@pytest.mark.parametrize("encode", [
    lambda k: k,
    lambda k: __import__("urllib.parse").parse.quote(k),
    lambda k: __import__("urllib.parse").parse.quote(k, safe=""),
    lambda k: __import__("urllib.parse").parse.quote_plus(k),
], ids=["raw", "quote", "quote_safe_empty", "quote_plus"])
def test_redact_hides_url_encoded_forms_of_the_key(dummy, encode):
    c = Dummy({"DUMMY_TEST_KEY": ODD_KEY})
    text = f"GET https://x/?api_key={encode(ODD_KEY)}&id=DGS10 failed"
    out = c.redact(text)
    assert out == "GET https://x/?api_key=***&id=DGS10 failed"


def test_client_logs_and_errors_never_carry_the_encoded_key(app, dummy, caplog):
    import logging
    import urllib.parse
    fake = FakeTransport().add("/x", status=503)
    client = HttpClient(Dummy({"DUMMY_TEST_KEY": ODD_KEY}), transport=fake, sleep=fake.sleep, max_retries=1)
    with caplog.at_level(logging.WARNING), pytest.raises(RetryableError) as exc:
        client.get("https://example.invalid/x", {"api_key": ODD_KEY, "id": "DGS10"})
    sent = urllib.parse.quote_plus(ODD_KEY)
    assert sent != ODD_KEY   # the request really carried the encoded form
    logged = " ".join(f"{r.getMessage()} {getattr(r, 'url', '')}" for r in caplog.records)
    assert "api_key=***" in str(exc.value) and "api_key=***" in logged
    for form in (ODD_KEY, sent, urllib.parse.quote(ODD_KEY), urllib.parse.quote(ODD_KEY, safe="")):
        assert form not in str(exc.value) and form not in logged
