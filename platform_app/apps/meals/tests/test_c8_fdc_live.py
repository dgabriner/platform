"""C8 live FDC lookup: off by default (no request at all), and when switched on it goes through
the core connector client, so the body cap and redirect guard apply. Fake transport only."""
import email.message
import io
import urllib.request
import urllib.response

import pytest

from platform_app.apps.meals import fdc_live
from platform_app.apps.meals.models.food import Food
from platform_app.core.connectors.base import NotConfigured, NotFound, PermanentError
from platform_app.core.connectors.http import HttpClient, UrllibTransport
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.extensions import db as _db

from ._c8 import FIXTURES

FAKE_KEY = "fake-fdc-key-123"


def _ws():
    from platform_app.core.workspaces import ensure_default_workspace
    return ensure_default_workspace().id


def _live(app, fake=None):
    app.config[fdc_live.LIVE_FLAG] = "1"
    app.config[fdc_live.KEY] = FAKE_KEY
    fake = fake or FakeTransport()
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep
    return fake


def test_off_by_default_and_never_reads_the_environment_in_tests(app, db, monkeypatch):
    monkeypatch.setenv(fdc_live.LIVE_FLAG, "1")
    monkeypatch.setenv(fdc_live.KEY, "from-env")
    fake = FakeTransport()
    app.extensions["connector_transport"] = fake
    assert fdc_live.status() == {"live": False, "configured": False, "flag": "MEALS_FDC_LIVE",
                                 "env_key": "FDC_API_KEY"}
    with pytest.raises(NotConfigured, match="Live FDC lookup is off"):
        fdc_live.lookup_and_load(171583, _ws())
    app.config[fdc_live.LIVE_FLAG] = "1"                       # flag on but no key: still nothing sent
    with pytest.raises(NotConfigured, match="FDC_API_KEY"):
        fdc_live.lookup_and_load(171583, _ws())
    assert fake.calls == []


def test_live_lookup_loads_one_food_and_redacts_the_key(app, db):
    fake = _live(app)
    fake.add("/fdc/v1/food/171583", json_file=str(FIXTURES / "food_171583_full.json"))
    r = fdc_live.lookup_and_load(171583, _ws())
    assert r["created"] == 1
    f = _db.session.execute(_db.select(Food).filter_by(fdc_id=171583)).scalar_one()
    assert f.source == "fdc_live" and f.per_100g()["208"] == 5.0 and f.store_section == "pantry"
    method, url, params = fake.calls[0]
    assert url == "https://api.nal.usda.gov/fdc/v1/food/171583" and params["api_key"] == FAKE_KEY
    conn = fdc_live.connector()
    assert FAKE_KEY not in conn.redact(f"{url}?api_key={FAKE_KEY}")
    assert "fake-fdc-key" not in str(fdc_live.status())


def test_unknown_food_and_refused_key(app, db):
    fake = _live(app)
    fake.add("/fdc/v1/food/1", status=404, body=b"not found")
    fake.add("/fdc/v1/food/2", status=403, body=b'{"error": "API_KEY_INVALID"}')
    with pytest.raises(NotFound):
        fdc_live.lookup_and_load(1, _ws())
    with pytest.raises(PermanentError, match="refused the key"):
        fdc_live.lookup_and_load(2, _ws())


def test_body_cap_applies(app, db):
    fake = _live(app)
    fake.add("/fdc/v1/food/3", body=b"{" + b" " * fdc_live.FdcConnector.max_body_bytes + b"}")
    with pytest.raises(PermanentError, match="byte cap"):
        fdc_live.lookup_and_load(3, _ws())
    assert _db.session.execute(_db.select(Food)).first() is None


def test_client_uses_the_redirect_guard_with_the_fdc_host_only(app):
    app.extensions.pop("connector_transport", None)
    transport = HttpClient(fdc_live.connector())._settings()[0]
    assert isinstance(transport, UrllibTransport)
    assert transport.allowed_hosts == frozenset({"api.nal.usda.gov"})
    assert transport.max_bytes == fdc_live.FdcConnector.max_body_bytes


class _FakeWeb(urllib.request.BaseHandler):
    """Answers before the real HTTP handlers, so nothing leaves the process."""
    handler_order = 100

    def __init__(self, routes):
        self.routes, self.seen = routes, []

    def _answer(self, req):
        self.seen.append(req.full_url.split("?")[0])
        status, value = self.routes[req.full_url.split("?")[0]]
        hdrs = email.message.Message()
        if status == 302:
            hdrs["Location"] = value
        resp = urllib.response.addinfourl(io.BytesIO(b"" if status == 302 else value), hdrs, req.full_url,
                                          code=status)
        resp.msg = "Found" if status == 302 else "OK"
        return resp

    http_open = https_open = _answer


def test_redirect_off_the_fdc_host_is_refused_end_to_end(app, db, monkeypatch):
    app.config.update({fdc_live.LIVE_FLAG: "1", fdc_live.KEY: FAKE_KEY, "CONNECTOR_ALLOW_NETWORK": True})
    app.extensions.pop("connector_transport", None)
    web = _FakeWeb({"https://api.nal.usda.gov/fdc/v1/food/171583": (302, "https://evil.example/food.json"),
                    "https://evil.example/food.json": (200, b"{}")})
    real = urllib.request.build_opener
    monkeypatch.setattr(urllib.request, "build_opener", lambda *h: real(*h, web))
    with pytest.raises(PermanentError, match="leaves the allowed hosts"):
        fdc_live.lookup_and_load(171583, _ws())
    assert web.seen == ["https://api.nal.usda.gov/fdc/v1/food/171583"]    # evil.example never asked
