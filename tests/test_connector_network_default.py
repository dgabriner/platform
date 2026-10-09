"""CONNECTOR_ALLOW_NETWORK defaults to false, including a missing config key."""
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

from platform_app.core.connectors.base import Connector
from platform_app.core.connectors.http import HttpClient, NetworkDisabled

ROOT = Path(__file__).resolve().parents[1]


def test_base_config_connector_allow_network_defaults_to_false():
    env = os.environ.copy()
    env.pop("CONNECTOR_ALLOW_NETWORK", None)
    env["PYTHONPATH"] = str(ROOT)
    code = (
        "import importlib\n"
        "from platform_app.core import config\n"
        "importlib.reload(config)\n"
        "assert config.BaseConfig.CONNECTOR_ALLOW_NETWORK is False\n"
        "assert config.DevelopmentConfig.CONNECTOR_ALLOW_NETWORK is False\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr


def _refuse_network(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("network opened")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse)


def test_rss_reads_fixture_when_network_flag_missing(app, monkeypatch):
    app.config.pop("CONNECTOR_ALLOW_NETWORK", None)
    _refuse_network(monkeypatch)
    from platform_app.apps.worlddata.rss import fetch_feed_body
    body = fetch_feed_body("https://www.techmeme.com/feed.xml")
    assert b"Fixture:" in body


def test_browser_reads_fixture_when_network_flag_missing(app, monkeypatch):
    app.config.pop("CONNECTOR_ALLOW_NETWORK", None)
    app.config["WORLDDATA_BROWSER_LIVE_FETCH"] = True
    _refuse_network(monkeypatch)
    from platform_app.apps.worlddata.browser import fetch_browser_body
    body = fetch_browser_body("https://www.eia.gov/todayinenergy/")
    assert b"fixture" in body.lower()


class _Bare(Connector):
    name = "bare_offline_default"
    base_url = "https://example.invalid"


def test_http_client_refuses_when_network_flag_missing(app):
    app.config.pop("CONNECTOR_ALLOW_NETWORK", None)
    app.extensions.pop("connector_transport", None)
    with pytest.raises(NetworkDisabled):
        HttpClient(_Bare()).get("https://example.invalid/missing")


def test_bare_urllib_transport_refuses_network(monkeypatch):
    from platform_app.core.connectors.http import UrllibTransport

    def boom(*a, **k):
        raise AssertionError("urlopen must not be called")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(NetworkDisabled):
        UrllibTransport()("GET", "https://example.com/x", {}, 5.0)


def test_no_app_context_settings_refuse_network():
    from platform_app.core.connectors.http import _app_settings
    _transport, _sleep, allow_network, _timeout, _retries = _app_settings()
    assert allow_network is False
