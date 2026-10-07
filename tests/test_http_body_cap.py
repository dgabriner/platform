"""Response body cap: read in chunks, stop past max_body_bytes, never retried. Offline."""
import urllib.request

import pytest

from platform_app.core.connectors import Connector, RetryableError
from platform_app.core.connectors.http import (
    DEFAULT_MAX_BODY_BYTES, BodyTooLarge, HttpClient, UrllibTransport,
)
from platform_app.core.connectors.testing import FakeTransport


class EndlessStream:
    """Fake urlopen response: yields chunks forever and counts how much was read."""
    status = 200

    def __init__(self, content_length=None):
        self.headers = {"Content-Length": str(content_length)} if content_length else {}
        self.read_bytes = 0

    def read(self, n=-1):
        if n is None or n < 0:
            raise AssertionError("unbounded read() on the response")
        self.read_bytes += n
        return b"x" * n

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Opener:
    def __init__(self, stream):
        self.stream = stream

    def open(self, req, timeout=None):
        return self.stream


def _serve(monkeypatch, stream):
    """The transport opens through urllib.request.build_opener (redirect guard); hand it the stream."""
    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: _Opener(stream))


def test_transport_stops_reading_past_the_cap(monkeypatch):
    stream = EndlessStream()
    _serve(monkeypatch, stream)
    t = UrllibTransport(allow_network=True, max_bytes=200_000)
    with pytest.raises(BodyTooLarge, match="200000 byte cap"):
        t("GET", "https://example.invalid/big?api_key=k", {}, 5)
    assert 200_000 < stream.read_bytes <= 200_000 + 64 * 1024     # stopped one chunk past


def test_content_length_over_cap_fails_before_reading(monkeypatch):
    stream = EndlessStream(content_length=10_000_000)
    _serve(monkeypatch, stream)
    with pytest.raises(BodyTooLarge):
        UrllibTransport(allow_network=True, max_bytes=1_000_000)("GET", "https://example.invalid/x", {}, 5)
    assert stream.read_bytes == 0


def test_body_too_large_is_permanent_not_retryable():
    assert not issubclass(BodyTooLarge, RetryableError)


class Small(Connector):
    name = "small_cap_test"
    base_url = "https://example.invalid"
    max_body_bytes = 1000


def test_client_refuses_oversized_body_once_without_retry(app):
    fake = FakeTransport().add("/x", body=b"y" * 5000)
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep
    with pytest.raises(BodyTooLarge):
        HttpClient(Small()).get("https://example.invalid/x")
    assert len(fake.calls) == 1 and fake.sleeps == []


def test_default_cap_and_per_connector_override(app):
    from platform_app.core.connectors import get_connector
    from platform_app.core.connectors.xlsx_lite import MAX_BODY_BYTES
    assert Connector.max_body_bytes == DEFAULT_MAX_BODY_BYTES == 50 * 1024 * 1024
    assert get_connector("fred").client.max_body_bytes == DEFAULT_MAX_BODY_BYTES
    assert get_connector("pinksheet").client.max_body_bytes == MAX_BODY_BYTES == 20 * 1024 * 1024
