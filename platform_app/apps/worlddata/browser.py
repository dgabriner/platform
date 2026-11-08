"""Browser-page fetch for World Data feeds: allowlist only, fixtures first, live off by default.

Live network fetch requires WORLDDATA_BROWSER_LIVE_FETCH=1 (or app config True) and
CONNECTOR_ALLOW_NETWORK true. That network flag defaults to false. Tests keep it false
and use fixtures or FakeTransport; a test that needs live network must be marked
@pytest.mark.network.
"""
from __future__ import annotations

import logging
import os
import re
from html.parser import HTMLParser
from pathlib import Path

from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.apps.worlddata.browser")

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "browser"

# Exact URL allowlist (no open crawl). Seed and poll only these browser_page URLs.
BROWSER_ALLOWLIST = frozenset({
    "https://www.eia.gov/todayinenergy/",
})

# Canonical allowlisted URL -> fixture HTML filename (offline seed/tests).
DEMO_BROWSER_FIXTURES = {
    "https://www.eia.gov/todayinenergy/": "eia_today_in_energy.html",
}


def browser_live_fetch_enabled() -> bool:
    """Live browser fetch is OFF unless explicitly enabled (env or app config)."""
    from flask import current_app, has_app_context
    if has_app_context() and "WORLDDATA_BROWSER_LIVE_FETCH" in current_app.config:
        return bool(current_app.config["WORLDDATA_BROWSER_LIVE_FETCH"])
    raw = (os.environ.get("WORLDDATA_BROWSER_LIVE_FETCH") or "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def normalize_browser_url(url: str) -> str:
    return (url or "").strip()


def is_allowlisted(url: str) -> bool:
    return normalize_browser_url(url) in BROWSER_ALLOWLIST


def fixture_path_for_url(url: str) -> Path | None:
    name = DEMO_BROWSER_FIXTURES.get(normalize_browser_url(url))
    if not name:
        return None
    path = FIXTURE_DIR / name
    return path if path.is_file() else None


class _TitleDescParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self._in_title = False
        self.title_parts: list[str] = []
        self.description = ""
        self._in_body = False
        self._skip_depth = 0
        self.body_parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            ad = {k.lower(): (v or "") for k, v in attrs}
            if ad.get("name", "").lower() == "description" and ad.get("content"):
                self.description = ad["content"].strip()
        elif tag == "body":
            self._in_body = True
        elif self._in_body and tag in ("script", "style", "noscript"):
            self._skip_depth += 1

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "body":
            self._in_body = False
        elif self._in_body and tag in ("script", "style", "noscript") and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._in_title:
            self.title_parts.append(data)
        elif self._in_body and self._skip_depth == 0:
            text = data.strip()
            if text:
                self.body_parts.append(text)


def parse_html_page(html: str, *, page_url: str) -> dict:
    """One news-shaped dict from a browser page (title, url, summary)."""
    parser = _TitleDescParser()
    parser.feed(html or "")
    title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip() or "(untitled page)"
    body = re.sub(r"\s+", " ", " ".join(parser.body_parts)).strip()
    summary = parser.description or body
    if len(summary) > 4000:
        summary = summary[:4000].rstrip() + "..."
    return {
        "title": title[:500],
        "url": page_url[:1000],
        "summary": summary or None,
        "published_at": None,
        "guid": page_url,
    }


def _archive_html(url: str, body: bytes, *, status: int = 200) -> str | None:
    """Store raw HTML via the connector archive helper when archiving is on."""
    from platform_app.core.connectors.archive import archive_response
    from platform_app.core.connectors.http import Response

    class _Shim:
        name = "worlddata_browser"

        def redact(self, text: str) -> str:
            return text

    resp = Response(status, body, {"content-type": "text/html; charset=utf-8"})
    return archive_response(_Shim(), url, resp)


def fetch_browser_body(url: str, *, allow_fixture: bool = True) -> bytes:
    """Load fixture when network is off or live flag is off; else GET via transport."""
    url = normalize_browser_url(url)
    if not is_allowlisted(url):
        raise PermissionError(f"URL not on browser allowlist: {url}")

    from flask import current_app

    path = fixture_path_for_url(url) if allow_fixture else None
    live = browser_live_fetch_enabled()
    network_ok = bool(current_app.config.get("CONNECTOR_ALLOW_NETWORK", False))

    # Prefer fixture unless live fetch is explicitly on AND network is allowed.
    if path is not None and not (live and network_ok):
        return path.read_bytes()

    if not live:
        if path is not None:
            return path.read_bytes()
        raise RuntimeError(
            "browser live fetch is off (set WORLDDATA_BROWSER_LIVE_FETCH=1); "
            f"no fixture for {url}")

    if not network_ok and current_app.extensions.get("connector_transport") is None:
        if path is not None:
            return path.read_bytes()
        raise RuntimeError("network disabled and no FakeTransport for browser fetch")

    transport = current_app.extensions.get("connector_transport")
    if transport is None:
        from platform_app.core.connectors.http import UrllibTransport
        transport = UrllibTransport(allow_network=network_ok)
    headers = {
        "User-Agent": "hello-db-worlddata/1 (allowlist; +https://example.invalid/bot)",
        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    }
    timeout = float(current_app.config.get("CONNECTOR_HTTP_TIMEOUT", 30))  # finite-ok: config timeout, default 30
    resp = transport("GET", url, headers, timeout)
    status = getattr(resp, "status", 200)
    if status >= 400:
        raise RuntimeError(f"HTTP {status} fetching browser page")
    body = resp.body or b""
    _archive_html(url, body, status=status)
    return body


def ingest_browser_page(feed, *, body: bytes | str | None = None, commit: bool = True) -> dict:
    """Fetch or use body, parse one HTML page into a NewsItem (fingerprint dedupe)."""
    from platform_app.apps.worlddata.models.news_item import NewsItem
    from platform_app.apps.worlddata.rss import fingerprint_for

    url = normalize_browser_url(feed.url)
    if not is_allowlisted(url):
        feed.last_error = f"URL not on browser allowlist: {url}"
        if commit:
            db.session.commit()
        return {"feed_id": feed.id, "error": feed.last_error, "added": 0}

    try:
        raw = body if body is not None else fetch_browser_body(url, allow_fixture=False)
        if isinstance(raw, bytes):
            if body is not None:
                _archive_html(url, raw)
            text = raw.decode("utf-8", errors="replace")
        else:
            text = raw
        entry = parse_html_page(text, page_url=url)
        fp = fingerprint_for(feed.id, guid=entry.get("guid"), link=entry.get("url"),
                             title=entry["title"])
        now = utcnow()
        exists = db.session.execute(
            db.select(NewsItem.id).where(
                NewsItem.workspace_id == feed.workspace_id,
                NewsItem.fingerprint == fp,
            ).limit(1)).first()
        added = 0
        if not exists:
            db.session.add(NewsItem(
                workspace_id=feed.workspace_id,
                feed_id=feed.id,
                title=entry["title"],
                url=entry.get("url"),
                summary=entry.get("summary"),
                published_at=entry.get("published_at"),
                fetched_at=now,
                fingerprint=fp,
            ))
            added = 1
        feed.last_fetched_at = now
        feed.last_error = None
        if commit:
            db.session.commit()
        return {"feed_id": feed.id, "parsed": 1, "added": added, "kind": "browser_page"}
    except Exception as exc:  # noqa: BLE001
        log.warning("browser ingest failed", extra={"feed_id": feed.id, "error": str(exc)})
        feed.last_error = str(exc)[:2000]
        if commit:
            db.session.commit()
        return {"feed_id": feed.id, "error": str(exc), "added": 0}
