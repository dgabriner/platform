"""Fixtures shared by tests/ (the Playwright smoke server lives here).

`live_server` is the same pattern the demo smoke test used: a threaded Werkzeug server on
127.0.0.1 with a throwaway SQLite file. App `seed()` hooks fill fixture rows. Live fetch and
connector network stay off. `page` skips when Playwright cannot launch a headless browser.
"""
import logging
import os
import shutil
import sys
import threading

import pytest
from werkzeug.serving import make_server

from platform_app import create_app
from platform_app.apps.demo.models import Greeting
from platform_app.core import registry
from platform_app.core.data.fake_seed import ensure_fake_series
from platform_app.core.extensions import db
from platform_app.core.models import User
from platform_app.core.workspaces import ensure_default_workspace, set_membership

E2E_EMAIL = "owner@e2e.local"
E2E_PASSWORD = "password123"


@pytest.fixture(autouse=True)
def host_lock_isolation(tmp_path_factory, monkeypatch, request):
    """No test, and no subprocess a test spawns, can write the real host-lock or health dirs.

    HOST_LOCK_DIR and STATUS_DIR are set in the environment with monkeypatch.setenv, so every
    child process inherits them. host_lock.DEFAULT_DIR (used only when HOST_LOCK_DIR is unset)
    and post_deploy_check.STATUS_DIR (read once at import; the --out-dir default) are patched
    too, so a test or a mutant that drops the env var still lands under the pytest basetemp.
    The checker is loaded by file path in its test module, so it is found as that module's `pdc`.
    """
    # A fresh dir beside the test's tmp_path (same pytest basetemp), so tmp_path itself stays
    # empty for tests that list it. The host-lock dir inside is left for the code to create.
    iso = tmp_path_factory.mktemp("iso-status")
    monkeypatch.setenv("HOST_LOCK_DIR", str(iso / "host-lock"))
    monkeypatch.setenv("STATUS_DIR", str(iso))
    mods = [sys.modules.get("host_lock")]
    pdc = getattr(request.module, "pdc", None)
    if pdc is not None and hasattr(pdc, "STATUS_DIR"):
        monkeypatch.setattr(pdc, "STATUS_DIR", str(iso))
        mods.append(getattr(pdc, "host_lock", None))
    for hl in mods:
        if hl is not None and hasattr(hl, "DEFAULT_DIR"):
            monkeypatch.setattr(hl, "DEFAULT_DIR", str(iso / "default-host-lock"))
    return iso


class _ServerURL(str):
    """Base URL of the live server, plus ERROR lines captured while it runs."""

    server_errors: list

    def __new__(cls, url, server_errors):
        obj = str.__new__(cls, url)
        obj.server_errors = server_errors
        return obj


class _E2EPage:
    """Playwright page plus console errors and any non-local request the page tried."""

    def __init__(self, page):
        self._page = page
        self.console_errors = []
        self.external_urls = []

    def __getattr__(self, name):
        return getattr(self._page, name)


class _ErrorCapture(logging.Handler):
    def __init__(self, bucket):
        super().__init__(level=logging.ERROR)
        self.bucket = bucket

    def emit(self, record):
        msg = f"{record.name}: {record.getMessage()}"
        if record.exc_info:
            msg += "\n" + logging.Formatter().formatException(record.exc_info)
        self.bucket.append(msg)


def _launch(playwright):
    """Same browser choice as the original smoke test. Skip (do not fail) if it will not start."""
    sync_api = playwright
    exe = os.environ.get("CHROME_PATH") or shutil.which("google-chrome") or shutil.which("chromium")
    try:
        if exe:
            return sync_api.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        return sync_api.chromium.launch()
    except Exception as exc:
        pytest.skip(f"no headless browser available: {exc}")


def _seed(app):
    """Owner login, the demo greeting, fake series, and every enabled app's seed()."""
    with app.app_context():
        db.create_all()
        ws = ensure_default_workspace()
        ensure_fake_series(commit=False)
        db.session.add(Greeting(name="World", message="Hello, world!", workspace_id=ws.id))
        user = User(email=E2E_EMAIL, name="Owner")
        user.set_password(E2E_PASSWORD)
        db.session.add(user)
        set_membership(user, ws, "owner")
        for pkg in registry.app_packages(registry.enabled_names()):
            seed = getattr(pkg, "seed", None)
            if seed is not None:
                seed()
        db.session.commit()


@pytest.fixture(scope="session")
def _e2e_browser():
    """Fail fast (as a skip) before any test builds a database, when no browser will launch."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = _launch(playwright)
        browser.close()
    yield True


@pytest.fixture()
def live_server(_e2e_browser, tmp_path):
    errors = []
    handler = _ErrorCapture(errors)
    root = logging.getLogger()
    app = create_app("testing", {
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'e2e.db'}",
        "CSRF_ENABLED": True,
        # Hermetic: no live connector calls, no World Data browser fetch, no map tiles.
        "CONNECTOR_ALLOW_NETWORK": False,
        "WORLDDATA_BROWSER_LIVE_FETCH": False,
        "MAP_STYLE_URL": None,
        "SCHEDULER_ENABLED": False,
        "ALERT_WEBHOOK_URL": None,
    })
    _seed(app)
    root.addHandler(handler)
    server = None
    try:
        errors.clear()
        server = make_server("127.0.0.1", 0, app, threaded=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield _ServerURL(f"http://127.0.0.1:{server.server_port}", errors)
    finally:
        if server is not None:
            server.shutdown()
        root.removeHandler(handler)


@pytest.fixture()
def page(_e2e_browser):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = _launch(playwright)
        raw = browser.new_page(viewport={"width": 1280, "height": 900})
        wrapped = _E2EPage(raw)

        def _on_console(msg):
            if msg.type == "error":
                wrapped.console_errors.append(msg.text)

        def _on_pageerror(err):
            wrapped.console_errors.append(str(err))

        def _route(route):
            url = route.request.url
            if url.startswith(("http://127.0.0.1", "http://localhost")):
                if url.split("?", 1)[0].endswith("/favicon.ico"):
                    route.fulfill(status=204, body=b"")
                    return
                route.continue_()
                return
            wrapped.external_urls.append(url)
            route.abort()

        raw.on("console", _on_console)
        raw.on("pageerror", _on_pageerror)
        raw.route("**/*", _route)
        try:
            yield wrapped
        finally:
            browser.close()
