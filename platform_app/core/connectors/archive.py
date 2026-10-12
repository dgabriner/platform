"""Optional raw response archive: every HTTP response a connector receives, as gzip JSON.

    <CONNECTOR_RAW_ARCHIVE_DIR or instance/raw_archive>/<connector>/<UTC day>/<time>-<run>-<id>.json.gz

Each file holds one response: {"connector", "url", "status", "fetched_at", "ingest_run_id",
"content_type", "size_bytes", "body"}. The URL and body pass through the connector's redact()
first, so an API key never lands on disk; "body" is the parsed JSON when it parses, else the
text. Retried responses (429, 5xx) are archived too.

Behind CONNECTOR_RAW_ARCHIVE (on by default, off in TestingConfig). Archiving never breaks an
ingest: a failed write is logged and skipped.

Retention: prune_archive() deletes files older than CONNECTOR_RAW_ARCHIVE_MAX_AGE_DAYS
(default 30), then the oldest files until the archive fits in CONNECTOR_RAW_ARCHIVE_MAX_MB
(default 1024). 0 turns either limit off. It runs from the nightly digest
(CONNECTOR_RAW_ARCHIVE_PRUNE_NIGHTLY, off in tests), as the `prune_raw_archive` job, and as
`flask data prune-archive [--dry-run]`.
"""
import gzip
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone

from platform_app.core.numbers import loads_finite, parse_finite

log = logging.getLogger("platform.connectors")


def archive_dir() -> str | None:
    """The archive root, or None when archiving is off or there is no app context."""
    from flask import current_app, has_app_context
    if not has_app_context() or not current_app.config.get("CONNECTOR_RAW_ARCHIVE"):
        return None
    return current_app.config.get("CONNECTOR_RAW_ARCHIVE_DIR") or os.path.join(current_app.instance_path,
                                                                             "raw_archive")


def archive_root() -> str | None:
    """Where archive files live, whether or not archiving is on now (old files may remain after
    it is turned off). None outside an app context."""
    from flask import current_app, has_app_context
    if not has_app_context():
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
        # loads_finite refuses nan, inf and 1e400. Those bodies stay text, so a non-finite
        # number is never stored as a JSON number in the archive.
        body = loads_finite(text) if text.strip() else None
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


ARCHIVE_SUFFIX = ".json.gz"
TMP_SUFFIX = ARCHIVE_SUFFIX + ".tmp"
STALE_TMP_SECONDS = 3600   # a .tmp this old is a write that died half way


def _archive_files(root: str) -> list[tuple[float, int, str]]:
    """(mtime, size, path) of every archive file under root, oldest first. Only our own file
    names are listed, and symlinks are never followed or deleted."""
    found = []
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(folder, d))]
        for name in files:
            if not (name.endswith(ARCHIVE_SUFFIX) or name.endswith(TMP_SUFFIX)):
                continue
            path = os.path.join(folder, name)
            try:
                st = os.lstat(path)
            except OSError:
                continue
            if os.path.islink(path):
                continue
            found.append((st.st_mtime, st.st_size, path))
    found.sort()
    return found


def _remove_empty_dirs(root: str) -> None:
    for folder, _dirs, _files in os.walk(root, topdown=False):
        if folder != root:
            try:
                os.rmdir(folder)   # only succeeds when empty
            except OSError:
                pass


def prune_archive(root: str | None = None, *, max_age_days: float | None = None, max_mb: float | None = None,
                  now: float | None = None, dry_run: bool = False) -> dict:
    """Apply the retention limits to the archive. Arguments default to the app config
    (CONNECTOR_RAW_ARCHIVE_MAX_AGE_DAYS, CONNECTOR_RAW_ARCHIVE_MAX_MB); 0 or None turns a limit
    off. Age comes from the file's modification time (written once, at fetch time). Returns
    counts; with dry_run=True nothing is deleted."""
    from flask import current_app, has_app_context
    cfg = current_app.config if has_app_context() else {}
    root = root or archive_root()
    if max_age_days is None:
        max_age_days = cfg.get("CONNECTOR_RAW_ARCHIVE_MAX_AGE_DAYS", 30) or 0
    if max_mb is None:
        max_mb = cfg.get("CONNECTOR_RAW_ARCHIVE_MAX_MB", 1024) or 0
    max_age_days = parse_finite(max_age_days, field="CONNECTOR_RAW_ARCHIVE_MAX_AGE_DAYS", min=0, max=36500)
    max_mb = parse_finite(max_mb, field="CONNECTOR_RAW_ARCHIVE_MAX_MB", min=0, max=1_000_000)
    result = {"root": root, "deleted_files": 0, "deleted_bytes": 0, "kept_files": 0, "kept_bytes": 0,
              "max_age_days": max_age_days or None, "max_mb": max_mb or None, "dry_run": dry_run}
    if not root or not os.path.isdir(root):
        return result
    now = time.time() if now is None else now
    files = _archive_files(root)
    doomed, kept = [], []
    for mtime, size, path in files:
        too_old = max_age_days and now - mtime > max_age_days * 86400
        stale_tmp = path.endswith(TMP_SUFFIX) and now - mtime > STALE_TMP_SECONDS
        (doomed if too_old or stale_tmp else kept).append((mtime, size, path))
    if max_mb:
        cap = int(max_mb * 1024 * 1024)
        total = sum(size for _m, size, _p in kept)
        while kept and total > cap:   # oldest first
            mtime, size, path = kept.pop(0)
            doomed.append((mtime, size, path))
            total -= size
    for _mtime, size, path in doomed:
        if not dry_run:
            try:
                os.remove(path)
            except OSError as exc:
                log.warning("raw archive prune could not delete a file", extra={"path": path, "error": str(exc)})
                kept.append((_mtime, size, path))
                continue
        result["deleted_files"] += 1
        result["deleted_bytes"] += size
    if not dry_run:
        _remove_empty_dirs(root)
    result["kept_files"] = len(kept)
    result["kept_bytes"] = sum(size for _m, size, _p in kept)
    log.info("raw archive pruned", extra={k: v for k, v in result.items() if k != "root"})
    return result
