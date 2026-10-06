"""Optional raw response archive: every HTTP response a connector receives, as gzip JSON.

    <CONNECTOR_RAW_ARCHIVE_DIR or instance/raw_archive>/<connector>/<UTC day>/<time>-<run>-<id>.json.gz

Each file holds one response: {"connector", "url", "status", "fetched_at", "ingest_run_id",
"content_type", "size_bytes", "body"}. The URL and body pass through the connector's redact()
first, so an API key never lands on disk; "body" is the parsed JSON when it parses, else the
text. Retried responses (429, 5xx) are archived too.

Behind CONNECTOR_RAW_ARCHIVE (on by default, off in TestingConfig). Archiving never breaks an
ingest: a failed write is logged and skipped. Files are not pruned yet (instance/ is not
committed); delete old day folders by hand if space matters.
"""
import gzip
import json
import logging
import os
import uuid
from datetime import datetime, timezone

log = logging.getLogger("platform.connectors")


def archive_dir() -> str | None:
    """The archive root, or None when archiving is off or there is no app context."""
    from flask import current_app, has_app_context
    if not has_app_context() or not current_app.config.get("CONNECTOR_RAW_ARCHIVE"):
        return None
    return current_app.config.get("CONNECTOR_RAW_ARCHIVE_DIR") or os.path.join(current_app.instance_path,
                                                                             "raw_archive")


def _safe_name(text: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in text)[:40] or "unknown"


def archive_response(connector, safe_url: str, resp, *, ingest_run_id: int | None = None) -> str | None:
    """Write one response; returns the file path, or None when off or the write failed."""
    root = archive_dir()
    if root is None:
        return None
    now = datetime.now(timezone.utc)
    text = connector.redact((resp.body or b"").decode("utf-8", errors="replace"))
    try:
        body = json.loads(text) if text.strip() else None
    except ValueError:
        body = text
    record = {
        "connector": connector.name,
        "url": safe_url,
        "status": resp.status,
        "fetched_at": now.isoformat().replace("+00:00", "Z"),
        "ingest_run_id": ingest_run_id,
        "content_type": (resp.headers or {}).get("content-type", ""),
        "size_bytes": len(resp.body or b""),
        "body": body,
    }
    folder = os.path.join(root, _safe_name(connector.name), now.strftime("%Y-%m-%d"))
    name = f"{now.strftime('%H%M%S%f')}-{ingest_run_id or 'adhoc'}-{uuid.uuid4().hex[:8]}.json.gz"
    path = os.path.join(folder, name)
    try:
        os.makedirs(folder, exist_ok=True)
        tmp = path + ".tmp"
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            json.dump(record, fh, ensure_ascii=False, default=str)
        os.replace(tmp, path)   # readers never see a half-written file
    except OSError as exc:
        log.warning("raw response archive write failed; continuing",
                    extra={"connector": connector.name, "url": safe_url, "error": str(exc)})
        return None
    return path


def read_archived(path: str) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)
