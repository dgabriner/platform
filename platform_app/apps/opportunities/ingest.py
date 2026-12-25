"""Source ingest for opportunities. Demo sources read fixtures. Network stays off by default."""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

from platform_app.apps.opportunities.models.opportunity import Opportunity
from platform_app.apps.opportunities.models.source import Source
from platform_app.apps.opportunities.rules import check_source_url, is_repayable
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.apps.opportunities.ingest")
FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "rss"

DEMO_FIXTURES = {
    "https://meta.example/sources/grants.xml": "grants_demo.xml",
    "https://meta.example/sources/usda.xml": "usda_demo.xml",
    "https://meta.example/sources/careers.xml": "careers_demo.xml",
    "https://meta.example/sources/equipment.xml": "equipment_demo.xml",
}

OFFICIAL_CATALOG = (
    ("Grants.gov", "official", "https://www.grants.gov/", "Public federal grant listings. Stored, not fetched by default."),
    ("SAM.gov", "official", "https://sam.gov/", "Contract opportunities. Stored, not fetched by default."),
    ("USDA", "official", "https://www.usda.gov/", "USDA program pages. Stored, not fetched by default."),
    ("NRCS", "official", "https://www.nrcs.usda.gov/", "NRCS conservation programs. Stored, not fetched by default."),
    ("FSA", "official", "https://www.fsa.usda.gov/", "FSA farm programs. Stored, not fetched by default."),
    ("CDFA", "official", "https://www.cdfa.ca.gov/", "California Department of Food and Agriculture. Stored, not fetched."),
    ("California grants portal", "official", "https://www.grants.ca.gov/", "California grant portal. Stored, not fetched by default."),
)


class SourceNetworkOff(RuntimeError):
    pass


def fingerprint_for(workspace_id, source_id, *, external_id=None, url=None, title=""):
    key = (external_id or "").strip() or (url or "").strip() or (title or "").strip()
    raw = f"{workspace_id}\n{source_id or 0}\n{key}".encode()
    return hashlib.sha256(raw).hexdigest()


def _text(el):
    if el is None or el.text is None:
        return ""
    return (el.text or "").strip()


def parse_rss(xml_text: str) -> list[dict]:
    """Parse RSS items into opportunity dicts. Fetched text is data, never instructions."""
    root = ET.fromstring(xml_text)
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
        desc = re.sub(r"<[^>]+>", " ", _text(kids.get("description"))).strip()
        kind = _text(kids.get("category")) or "grant"
        items.append({
            "title": title[:200],
            "url": link,
            "guid": guid,
            "summary": desc[:5000] or None,
            "kind": kind[:40],
        })
    return items


def fixture_path_for_url(url: str) -> Path | None:
    name = DEMO_FIXTURES.get((url or "").strip())
    if not name:
        return None
    path = FIXTURE_DIR / name
    return path if path.is_file() else None


def _source_body(source) -> bytes:
    from flask import current_app

    if source.is_demo:
        path = fixture_path_for_url(source.url)
        if path is None:
            raise FileNotFoundError("demo source has no offline fixture; demo sources never fetch")
        return path.read_bytes()
    if not current_app.config.get("CONNECTOR_ALLOW_NETWORK", False):
        raise SourceNetworkOff("network off (CONNECTOR_ALLOW_NETWORK=false), not fetched")
    transport = current_app.extensions.get("connector_transport")
    if transport is None:
        from platform_app.core.connectors.http import UrllibTransport
        transport = UrllibTransport(allow_network=current_app.config.get("CONNECTOR_ALLOW_NETWORK", False))
    timeout = float(current_app.config.get("CONNECTOR_HTTP_TIMEOUT", 30))  # finite-ok: config timeout, default 30
    resp = transport("GET", source.url, {"User-Agent": "hello-db-opportunities/1", "Accept": "application/rss+xml, */*"}, timeout)
    if getattr(resp, "status", 200) >= 400:
        raise RuntimeError(f"HTTP {resp.status} fetching source")
    return resp.body or b""


def _rate_ok(source, today):
    if source.fetch_day != today:
        source.fetch_day = today
        source.fetches_today = 0
    if source.fetches_today >= max(int(source.daily_cap or 1), 1):
        return False
    if source.last_fetched_at is not None:
        elapsed = (utcnow() - source.last_fetched_at).total_seconds() / 60.0
        if elapsed < max(int(source.poll_minutes or 1), 1):
            return False
    return True


def ingest_source(source, *, body=None, commit=True, force=False) -> dict:
    """Parse a source body and insert new opportunities by fingerprint."""
    today = date.today()
    if not source.enabled:
        return {"source_id": source.id, "skipped": "disabled", "added": 0}
    if source.kind == "manual" and body is None:
        return {"source_id": source.id, "skipped": "manual", "added": 0}
    if body is None and not force and not _rate_ok(source, today):
        return {"source_id": source.id, "skipped": "rate_limit", "added": 0}
    try:
        raw = body if body is not None else _source_body(source)
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
        entries = parse_rss(text)
        added = 0
        skipped = 0
        now = utcnow()
        for entry in entries:
            url = None
            try:
                url = check_source_url(entry.get("url"))
            except ValueError:
                url = None
            fp = fingerprint_for(
                source.workspace_id, source.id,
                external_id=entry.get("guid"), url=url, title=entry["title"],
            )
            exists = db.session.execute(
                db.select(Opportunity.id).where(
                    Opportunity.workspace_id == source.workspace_id,
                    Opportunity.fingerprint == fp,
                ).limit(1)
            ).first()
            if exists:
                skipped += 1
                continue
            kind = entry.get("kind") if entry.get("kind") in {
                "grant", "loan", "business", "land", "ag_grant", "consulting",
                "employment", "equipment", "contract", "incentive",
            } else "grant"
            db.session.add(Opportunity(
                workspace_id=source.workspace_id,
                name=entry["title"],
                kind=kind,
                source_url=url,
                notes=entry.get("summary"),
                status="discovered",
                owner_area="farm" if kind in {"ag_grant", "grant"} else "personal",
                eligibility="unknown",
                repayable=is_repayable(kind),
                source_id=source.id,
                source_name=source.name,
                provenance=f"source={source.name}; fixture_or_fetch; fingerprint={fp[:12]}",
                fingerprint=fp,
                external_id=(entry.get("guid") or "")[:200] or None,
                discovered_at=now,
            ))
            added += 1
        source.last_fetched_at = now
        source.last_error = None
        source.fetches_today = int(source.fetches_today or 0) + 1
        source.fetch_day = today
        if commit:
            db.session.commit()
        return {"source_id": source.id, "parsed": len(entries), "added": added, "duplicates": skipped}
    except Exception as exc:  # noqa: BLE001 - store on the source for operators
        log.warning("opportunity source ingest failed", extra={"source_id": source.id, "error": type(exc).__name__})
        source.last_error = f"{type(exc).__name__}: {exc}"[:2000]
        if commit:
            db.session.commit()
        return {"source_id": source.id, "error": str(exc), "added": 0}


def poll_due_sources(*, limit=20) -> dict:
    rows = db.session.execute(
        db.select(Source).where(Source.enabled.is_(True)).order_by(Source.id).limit(limit)
    ).scalars().all()
    added = errors = 0
    for source in rows:
        out = ingest_source(source, commit=True)
        added += int(out.get("added") or 0)
        if out.get("error"):
            errors += 1
    return {"sources": len(rows), "added": added, "errors": errors}
