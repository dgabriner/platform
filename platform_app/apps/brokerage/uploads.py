"""Documents shared in a deal room: checks and storage outside the web root.

    upload_dir()                   BROKERAGE_UPLOAD_DIR (config, then env), or None: uploads off
    save(room, uploader, file)     a Document added to the session (caller commits), or ValueError
                                   with a message fit to show the user
    path_for(doc)                  the absolute path of a stored file; ValueError for any stored
                                   name that is not one this module made
    discard(stored_name)           delete a stored file (cleanup when the database write fails)

A file is accepted only when its extension is in constants.UPLOAD_TYPES, it is not empty, it is
at most constants.UPLOAD_MAX_BYTES, and its first bytes match that type (a renamed program is
refused). It is stored under a random name (32 hex characters plus the extension), never under
anything the user typed, with owner-only permissions.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import secrets
import zipfile

from flask import current_app
from werkzeug.utils import secure_filename

from platform_app.apps.brokerage import constants
from platform_app.apps.brokerage.models.room import Document
from platform_app.core.extensions import db

log = logging.getLogger("platform.brokerage.uploads")

FILENAME_MAX = 160
TYPES_TEXT = "a PDF, PNG, JPEG or Word (.docx) file"
OFF_MESSAGE = "Document sharing is switched off on this server."

_STORED_RE = re.compile(r"[0-9a-f]{32}\.(?:" + "|".join(re.escape(e) for e in sorted(constants.UPLOAD_TYPES)) + ")")
_MAGIC = {
    "pdf": (b"%PDF-",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "docx": (b"PK\x03\x04",),
}


def upload_dir() -> str | None:
    """Where uploads live, or None when document sharing is switched off."""
    value = current_app.config.get("BROKERAGE_UPLOAD_DIR") or os.environ.get("BROKERAGE_UPLOAD_DIR") or ""
    value = str(value).strip()
    return value or None


def limit_text() -> str:
    """The upload limit in words, for example "10 MB"."""
    mb = constants.UPLOAD_MAX_BYTES / (1024 * 1024)
    return f"{mb:g} MB" if mb >= 1 else f"{constants.UPLOAD_MAX_BYTES:,} bytes"


def _name_and_ext(raw) -> tuple[str, str]:
    """(clean download name, lowercased extension) from the name the browser sent."""
    raw = (raw or "").strip()
    clean = secure_filename(raw)
    ext = clean.rsplit(".", 1)[1].lower() if "." in clean else ""
    if not ext and "." in raw:
        # A name written only in another script ("contract.pdf" in Chinese) cleans down to "pdf".
        ext = secure_filename(raw.rsplit(".", 1)[1]).lower()
        clean = ""
    if ext not in constants.UPLOAD_TYPES:
        return "", ext
    if not clean.lower().endswith("." + ext):
        clean = ""
    if len(clean) > FILENAME_MAX:
        stem, _, suffix = clean.rpartition(".")
        clean = stem[:FILENAME_MAX - len(suffix) - 1] + "." + suffix
    return clean or f"document.{ext}", ext


def _content_matches(ext: str, data: bytes) -> bool:
    magic = _MAGIC.get(ext)
    if not magic or not data.startswith(magic):
        return False
    if ext == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                return "word/document.xml" in zf.namelist()
        except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError, EOFError, KeyError,
                NotImplementedError):
            return False
    return True


def save(room, uploader, file_storage) -> Document:
    """Check `file_storage` (a werkzeug FileStorage) and store it for `room`."""
    if file_storage is None or not (file_storage.filename or "").strip():
        raise ValueError(f"Pick a file to share: {TYPES_TEXT}.")
    filename, ext = _name_and_ext(file_storage.filename)
    if ext not in constants.UPLOAD_TYPES:
        raise ValueError(f"That kind of file cannot be shared. Share {TYPES_TEXT}.")
    limit = int(constants.UPLOAD_MAX_BYTES)
    data = file_storage.stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"That file is too big. The limit is {limit_text()}.")
    if not data:
        raise ValueError("That file is empty.")
    if not _content_matches(ext, data):
        if ext == "docx":
            raise ValueError("That Word file could not be read. Save it as .docx and try again.")
        raise ValueError(f"That file is not really a .{ext} file. Share {TYPES_TEXT}.")
    folder = upload_dir()
    if folder is None:
        raise ValueError(OFF_MESSAGE)
    stored_name = secrets.token_hex(16) + "." + ext
    path = os.path.join(os.path.abspath(folder), stored_name)
    try:
        os.makedirs(os.path.abspath(folder), mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
    except OSError:
        log.exception("brokerage upload could not be written", extra={"room_id": room.id})
        raise ValueError("The file could not be saved. Try again in a minute.") from None
    doc = Document(workspace_id=room.workspace_id, room_id=room.id, uploader_id=uploader.id, filename=filename,
                   stored_name=stored_name, content_type=constants.UPLOAD_TYPES[ext], size_bytes=len(data),
                   sha256=hashlib.sha256(data).hexdigest())
    db.session.add(doc)
    db.session.flush()
    return doc


def _stored_path(name) -> str:
    if not isinstance(name, str) or not _STORED_RE.fullmatch(name):
        raise ValueError("not a stored document name")
    folder = upload_dir()
    if folder is None:
        raise ValueError(OFF_MESSAGE)
    return os.path.join(os.path.abspath(folder), name)


def path_for(doc) -> str:
    """Absolute path of `doc`'s bytes. Refuses (ValueError) any stored name this module did not
    make (exactly 32 hex characters, a dot and an allowed extension), so a tampered row can never
    point outside the upload folder. User input is never joined into a path."""
    return _stored_path(getattr(doc, "stored_name", None))


def extension(doc) -> str:
    """The extension of a stored name that path_for accepted."""
    return doc.stored_name.rsplit(".", 1)[1]


def discard(stored_name: str) -> None:
    """Delete a stored file if it exists (a failed database write must not leave it behind)."""
    try:
        os.remove(_stored_path(stored_name))
    except (ValueError, OSError):
        pass
