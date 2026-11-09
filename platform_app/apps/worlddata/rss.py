"""RSS parse and ingest for World Data feeds (offline fixtures in tests and seed)."""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.apps.worlddata.rss")

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "rss"

# Canonical demo feed URLs -> fixture filename (used by seed and FakeTransport in tests).
DEMO_FEED_FIXTURES = {
    "https://www.techmeme.com/feed.xml": "techmeme.xml",
    "https://www.eia.gov/rss/todayinenergy.xml": "eia_today_in_energy.xml",
}


def fixture_path_for_url(url: str) -> Path | None:
    name = DEMO_FEED_FIXTURES.get((url or "").strip())
    if not name:
        return None
    path = FIXTURE_DIR / name
    return path if path.is_file() else None


def fingerprint_for(feed_id: int, *, guid: str | None, link: str | None, title: str) -> str:
    """Stable sha256 hex for dedupe within a workspace."""
    key = (guid or "").strip() or (link or "").strip() or (title or "").strip()
    raw = f"{feed_id}\n{key}".encode()
    return hashlib.sha256(raw).hexdigest()


def _text(el: ET.Element | None) -> str:
    if el is None or el.text is None:
        return ""
    return (el.text or "").strip()


def _strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", " ", text or "").strip()


def _parse_pubdate(raw: str) -> datetime | None:
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except (TypeError, ValueError, IndexError, OverflowError):
        pass
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
    except ValueError:
        return None


def parse_rss(xml_text: str) -> list[dict]:
    """Parse RSS 2.0 channel items into dicts (title, url, summary, published_at, guid)."""
    root = ET.fromstring(xml_text)
    # Handle default namespaces lightly: look for item anywhere
    items = []
    for item in root.iter():
        tag = item.tag.split("}")[-1] if "}" in item.tag else item.tag
        if tag != "item":
            continue
        kids = {}
        for child in list(item):
            ctag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
            kids[ctag] = child
        title = _text(kids.get("title")) or "(untitled)"
        link = _text(kids.get("link")) or None
        guid = _text(kids.get("guid")) or None
        desc = _strip_html(_text(kids.get("description")))
        pub = _parse_pubdate(_text(kids.get("pubDate")))
        items.append({
            "title": title[:500],
            "url": (link or "")[:1000] or None,
            "summary": desc or None,
            "published_at": pub,
            "guid": guid,
        })
    return items


def fetch_feed_body(url: str, *, allow_fixture: bool = True) -> bytes:
    """GET the feed URL via connector transport (FakeTransport in tests). Offline: fixture file."""
    if allow_fixture:
        path = fixture_path_for_url(url)
        if path is not None:
            from flask import current_app
            # Prefer fixture when network is off (tests / demo without live fetch).
            if not current_app.config.get("CONNECTOR_ALLOW_NETWORK", False):
                return path.read_bytes()
    from flask import current_app
    transport = current_app.extensions.get("connector_transport")
    if transport is None:
        from platform_app.core.connectors.http import UrllibTransport
        transport = UrllibTransport(allow_network=current_app.config.get("CONNECTOR_ALLOW_NETWORK", False))
    headers = {
        "User-Agent": "hello-db-worlddata/1",
        "Accept": "application/rss+xml, application/xml, text/xml, */*",
    }
    timeout = float(current_app.config.get("CONNECTOR_HTTP_TIMEOUT", 30))  # finite-ok: config timeout, default 30
    resp = transport("GET", url, headers, timeout)
    if getattr(resp, "status", 200) >= 400:
        raise RuntimeError(f"HTTP {resp.status} fetching feed")
    return resp.body or b""


class FeedNetworkOff(RuntimeError):
    pass


def _feed_body(feed) -> bytes | None:
    """Body for a poll, chosen by the row's is_demo flag, never by its URL.

    A demo row reads only its offline fixture and never fetches. A real row never reads a
    fixture, and with CONNECTOR_ALLOW_NETWORK false it is not fetched at all (0 items)."""
    from flask import current_app
    if getattr(feed, "is_demo", False):
        if feed.kind == "browser_page":
            from platform_app.apps.worlddata.browser import fixture_path_for_url as browser_fixture
            path = browser_fixture(feed.url)
        else:
            path = fixture_path_for_url(feed.url)
        if path is None:
            raise FileNotFoundError("demo feed has no offline fixture; demo feeds never fetch")
        return path.read_bytes()
    if not current_app.config.get("CONNECTOR_ALLOW_NETWORK", False):
        raise FeedNetworkOff("network off (CONNECTOR_ALLOW_NETWORK=false), not fetched")
    if feed.kind == "browser_page":
        return None  # ingest_browser_page fetches (allowlist, live flag, archive), no fixture
    return fetch_feed_body(feed.url, allow_fixture=False)


def ingest_feed(feed, *, body: bytes | str | None = None, commit: bool = True) -> dict:
    """Fetch (or use body), parse RSS, insert new NewsItems by fingerprint. Updates feed stamps."""
    from platform_app.apps.worlddata.models.news_item import NewsItem

    if body is None and feed.kind in ("rss", "browser_page"):
        try:
            body = _feed_body(feed)
        except Exception as exc:  # noqa: BLE001 - recorded on the feed, items kept
            log.warning("feed fetch failed", extra={"feed_id": feed.id, "error": type(exc).__name__})
            feed.last_error = f"{type(exc).__name__}: {exc}"[:2000]
            if commit:
                db.session.commit()
            return {"feed_id": feed.id, "error": str(exc), "added": 0}
    if feed.kind == "browser_page":
        from platform_app.apps.worlddata.browser import ingest_browser_page
        return ingest_browser_page(feed, body=body, commit=commit)
    if feed.kind != "rss":
        feed.last_error = f"kind {feed.kind!r} not supported"
        if commit:
            db.session.commit()
        return {"feed_id": feed.id, "skipped": "kind", "added": 0}

    try:
        raw = body if body is not None else fetch_feed_body(feed.url, allow_fixture=False)
        if isinstance(raw, bytes):
            text = raw.decode("utf-8", errors="replace")
        else:
            text = raw
        entries = parse_rss(text)
        added = 0
        now = utcnow()
        for entry in entries:
            fp = fingerprint_for(feed.id, guid=entry.get("guid"), link=entry.get("url"),
                                 title=entry["title"])
            exists = db.session.execute(
                db.select(NewsItem.id).where(
                    NewsItem.workspace_id == feed.workspace_id,
                    NewsItem.fingerprint == fp,
                ).limit(1)).first()
            if exists:
                continue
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
            added += 1
        feed.last_fetched_at = now
        feed.last_error = None
        if commit:
            db.session.commit()
        return {"feed_id": feed.id, "parsed": len(entries), "added": added}
    except Exception as exc:  # noqa: BLE001 - store on feed for operators
        log.warning("feed ingest failed", extra={"feed_id": feed.id, "error": str(exc)})
        feed.last_error = str(exc)[:2000]
        if commit:
            db.session.commit()
        return {"feed_id": feed.id, "error": str(exc), "added": 0}


def feeds_due(*, now=None, limit: int = 50) -> list:
    """Enabled RSS and browser_page feeds whose poll interval has elapsed (or never fetched)."""
    from datetime import timedelta

    from platform_app.apps.worlddata.models.feed import Feed
    now = now or utcnow()
    rows = db.session.execute(
        db.select(Feed).where(Feed.enabled.is_(True), Feed.kind.in_(("rss", "browser_page")))
        .order_by(Feed.last_fetched_at.is_(None).desc(), Feed.id).limit(limit * 3)
    ).scalars().all()
    due = []
    for feed in rows:
        mins = max(int(feed.poll_minutes or 60), 1)
        if feed.last_error and feed.updated_at and feed.updated_at + timedelta(minutes=mins) > now:
            continue  # failed inside this interval: back off, do not hammer a down host
        if feed.last_fetched_at is None:
            due.append(feed)
        elif feed.last_fetched_at + timedelta(minutes=mins) <= now:
            due.append(feed)
        if len(due) >= limit:
            break
    return due


def poll_due_feeds(*, now=None, limit: int = 50) -> dict:
    """Ingest every due RSS or browser_page feed; returns aggregate counts."""
    due = feeds_due(now=now, limit=limit)
    total_added = 0
    errors = 0
    for feed in due:
        try:
            out = ingest_feed(feed, commit=True)
        except Exception as exc:  # noqa: BLE001 - one bad feed must not stop the rest
            db.session.rollback()
            log.warning("feed poll crashed", extra={"feed_id": feed.id, "error": type(exc).__name__})
            feed.last_error = f"{type(exc).__name__}: {exc}"[:2000]
            out = {"feed_id": feed.id, "error": str(exc), "added": 0}
        total_added += int(out.get("added") or 0)
        if out.get("error"):
            errors += 1
            # Stamp the failure so feeds_due() waits a full poll interval before retrying.
            feed.updated_at = utcnow()
            db.session.commit()
    return {"feeds": len(due), "added": total_added, "errors": errors}
