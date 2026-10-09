"""Redirects on the real transport: never https to http; with a host allowlist (Pink Sheet),
never to another host. Fake 302s go through urllib's own opener chain; no network."""
import email.message
import io
import urllib.request
import urllib.response

import pytest

from platform_app.core.connectors import PermanentError, RetryableError, get_connector
from platform_app.core.connectors.http import HttpClient, RedirectGuard, RedirectRefused, UrllibTransport
from platform_app.core.connectors.pinksheet import ALLOWED_HOSTS

_real_build_opener = urllib.request.build_opener


class FakeWeb(urllib.request.BaseHandler):
    """Answers http(s) requests from a dict: url -> (status, location or body). Runs before the
    real HTTP handlers, so nothing leaves the process."""
    handler_order = 100

    def __init__(self, routes):
        self.routes = routes
        self.seen = []

    def _answer(self, req):
        url = req.full_url
        self.seen.append(url)
        status, value = self.routes[url.split("?")[0]]
        hdrs = email.message.Message()
        if status in (301, 302, 303, 307, 308):
            hdrs["Location"] = value
            body = b""
        else:
            body = value
        resp = urllib.response.addinfourl(io.BytesIO(body), hdrs, url, code=status)
        resp.msg = "Found" if status == 302 else "OK"
        return resp

    http_open = https_open = _answer


@pytest.fixture()
def web(monkeypatch):
    def install(routes):
        fake = FakeWeb(routes)
        monkeypatch.setattr(urllib.request, "build_opener",
                            lambda *handlers: _real_build_opener(*handlers, fake))
        return fake
    return install


def test_https_to_http_redirect_is_refused_by_default(web):
    fake = web({"https://a.example/x": (302, "http://a.example/y"),
                "http://a.example/y": (200, b"plain")})
    with pytest.raises(RedirectRefused, match="downgrades https to http"):
        UrllibTransport(allow_network=True)("GET", "https://a.example/x?api_key=secret", {}, 5)
    assert fake.seen == ["https://a.example/x?api_key=secret"]     # the http URL was never requested


def test_refusal_is_permanent_and_message_has_no_query(web):
    web({"https://a.example/x": (302, "http://a.example/y?token=t")})
    with pytest.raises(RedirectRefused) as exc:
        UrllibTransport(allow_network=True)("GET", "https://a.example/x?api_key=secret", {}, 5)
    assert isinstance(exc.value, PermanentError) and not isinstance(exc.value, RetryableError)
    assert "secret" not in str(exc.value) and "token" not in str(exc.value)


def test_without_allowlist_other_redirects_keep_default_behavior(web):
    fake = web({"https://a.example/x": (302, "https://b.example/y"),
                "https://b.example/y": (302, "/z"),
                "https://b.example/z": (200, b"done"),
                "http://plain.example/p": (302, "http://other.example/q"),
                "http://other.example/q": (200, b"ok")})
    r = UrllibTransport(allow_network=True)("GET", "https://a.example/x", {}, 5)
    assert r.status == 200 and r.body == b"done"
    assert fake.seen[-1] == "https://b.example/z"
    assert UrllibTransport(allow_network=True)("GET", "http://plain.example/p", {}, 5).body == b"ok"


def test_allowlist_refuses_cross_host_redirect(web):
    fake = web({"https://thedocs.worldbank.org/a.xlsx": (302, "https://evil.example/a.xlsx"),
                "https://evil.example/a.xlsx": (200, b"bad")})
    t = UrllibTransport(allow_network=True, allowed_hosts=ALLOWED_HOSTS)
    with pytest.raises(RedirectRefused, match="leaves the allowed hosts"):
        t("GET", "https://thedocs.worldbank.org/a.xlsx", {}, 5)
    assert fake.seen == ["https://thedocs.worldbank.org/a.xlsx"]


def test_allowlist_permits_same_host_redirect(web):
    web({"https://thedocs.worldbank.org/a.xlsx": (302, "/en/doc/b.xlsx"),
         "https://thedocs.worldbank.org/en/doc/b.xlsx": (200, b"PK workbook")})
    r = UrllibTransport(allow_network=True, allowed_hosts=ALLOWED_HOSTS)("GET", "https://thedocs.worldbank.org/a.xlsx", {}, 5)
    assert r.status == 200 and r.body == b"PK workbook"


def test_guard_unit_cases():
    g = RedirectGuard({"Thedocs.WorldBank.org"})
    req = urllib.request.Request("https://thedocs.worldbank.org/a")
    hdrs = email.message.Message()
    ok = g.redirect_request(req, None, 302, "Found", hdrs, "https://THEDOCS.worldbank.org/b")
    assert ok.full_url == "https://THEDOCS.worldbank.org/b"
    for bad in ("http://thedocs.worldbank.org/b", "https://thedocs.worldbank.org.evil.example/b",
                "https://evil.example/b"):
        with pytest.raises(RedirectRefused):
            g.redirect_request(req, io.BytesIO(b""), 302, "Found", hdrs, bad)


def test_client_passes_connector_allowlist_to_real_transport(app):
    app.extensions.pop("connector_transport", None)
    pink = get_connector("pinksheet")
    assert pink.allowed_hosts == ALLOWED_HOSTS
    transport = HttpClient(pink)._settings()[0]
    assert isinstance(transport, UrllibTransport) and transport.allowed_hosts == ALLOWED_HOSTS
    assert HttpClient(get_connector("fred"))._settings()[0].allowed_hosts is None
