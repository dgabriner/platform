"""Minimal OOXML (.xlsx) reader for connector fixtures and the Pink Sheet workbook.

Stdlib only (zipfile + ElementTree). Supports inlineStr and shared-string cells, and
plain numeric values. Enough for a single sheet of monthly commodity columns; not a
general spreadsheet library. Prefer this over adding openpyxl.

Untrusted input: the body is capped (MAX_BODY_BYTES). The sizes in the zip directory
(ZipInfo.file_size) are only a cheap first check, because a crafted zip can understate
them; every member is then read through zf.open() in 1 MB chunks with a running byte
limit per member (MAX_MEMBER_BYTES) and in total (MAX_TOTAL_UNCOMPRESSED), so memory stays
bounded whatever the directory claims. ZipFile.read is never used: it inflates up to about
2 GB in one call before trimming to the declared size. Column letters past XFD (Excel's
last column) are refused. Any malformed or oversized workbook raises ValueError.
"""
from __future__ import annotations

import io
import logging
import re
import zipfile
from xml.etree import ElementTree as ET

from platform_app.core.numbers import NotFiniteError, parse_finite

log = logging.getLogger("platform.connectors")

MAX_BODY_BYTES = 20 * 1024 * 1024          # downloaded workbook (compressed)
MAX_MEMBER_BYTES = 64 * 1024 * 1024        # one uncompressed zip member
MAX_TOTAL_UNCOMPRESSED = 128 * 1024 * 1024  # all members together
MAX_COLUMNS = 16384                        # XFD, Excel's last column
READ_CHUNK = 1024 * 1024                   # bytes inflated per read() call

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_CELL_REF = re.compile(r"^([A-Z]+)(\d+)$")


def _col_index(letters: str) -> int:
    if len(letters) > 3:
        raise ValueError(f"column {letters!r} is past XFD")
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    if n > MAX_COLUMNS:
        raise ValueError(f"column {letters!r} is past XFD")
    return n - 1


def _check_sizes(zf: zipfile.ZipFile) -> None:
    """Cheap first check from the zip directory: refuses an honest oversized zip before any
    inflating. Not sufficient alone (the directory can understate sizes); _MemberReader
    enforces the real limits while reading."""
    total = 0
    for info in zf.infolist():
        if info.file_size > MAX_MEMBER_BYTES:
            raise ValueError(f"xlsx member {info.filename!r} too large when uncompressed")
        total += info.file_size
        if total > MAX_TOTAL_UNCOMPRESSED:
            raise ValueError("xlsx too large when uncompressed")


class _MemberReader:
    """Reads zip members in READ_CHUNK pieces, counting the bytes actually inflated against a
    per-member and a running total limit (ValueError when either is passed)."""

    def __init__(self, zf: zipfile.ZipFile):
        self.zf = zf
        self.total = 0

    def read(self, name: str) -> bytes:
        parts, size = [], 0
        with self.zf.open(name) as fh:
            while True:
                chunk = fh.read(READ_CHUNK)
                if not chunk:
                    return b"".join(parts)
                size += len(chunk)
                self.total += len(chunk)
                if size > MAX_MEMBER_BYTES:
                    raise ValueError(f"xlsx member {name!r} too large when uncompressed")
                if self.total > MAX_TOTAL_UNCOMPRESSED:
                    raise ValueError("xlsx too large when uncompressed")
                parts.append(chunk)


def _shared_strings(reader: _MemberReader) -> list[str]:
    try:
        raw = reader.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    root = ET.fromstring(raw)
    out = []
    for si in root.findall("m:si", NS):
        texts = [t.text or "" for t in si.findall(".//m:t", NS)]
        out.append("".join(texts))
    return out


def _sheet_paths(reader: _MemberReader) -> list[tuple[str, str]]:
    """Return [(sheet_name, zip_path), ...] in workbook order."""
    wb = ET.fromstring(reader.read("xl/workbook.xml"))
    try:
        rels = ET.fromstring(reader.read("xl/_rels/workbook.xml.rels"))
    except KeyError:
        rels = None
    rid_to_target = {}
    if rels is not None:
        for rel in rels:
            rid = rel.attrib.get("Id")
            target = rel.attrib.get("Target")
            if rid and target:
                rid_to_target[rid] = target if target.startswith("xl/") else f"xl/{target.lstrip('/')}"
    sheets = []
    for sh in wb.findall("m:sheets/m:sheet", NS):
        name = sh.attrib.get("name") or "Sheet"
        rid = sh.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        path = rid_to_target.get(rid) if rid else None
        if path is None:
            # Fallback: first worksheet
            path = "xl/worksheets/sheet1.xml"
        sheets.append((name, path))
    return sheets


def _cell_value(cell, shared: list[str]):
    ctype = cell.attrib.get("t")
    if ctype == "inlineStr":
        texts = [t.text or "" for t in cell.findall(".//m:t", NS)]
        return "".join(texts)
    v = cell.find("m:v", NS)
    if v is None or v.text is None:
        return None
    if ctype == "s":
        try:
            return shared[int(v.text)]
        except (IndexError, ValueError):
            return None
    if ctype == "b":
        return v.text == "1"
    # number or general. nan, inf and 1e400 are not returned as floats.
    text = v.text.strip()
    lower = text.lstrip("+-").lower()
    if "." in text or "e" in lower or lower in ("nan", "inf", "infinity"):
        try:
            return parse_finite(text, field="cell")
        except NotFiniteError as err:
            if err.kind == "nonfinite":
                log.warning("xlsx: skipped non-finite cell")
                return None
            return text
    try:
        return int(text)
    except ValueError:
        return text


def read_sheet_rows(body: bytes, *, sheet_name: str | None = None) -> list[list]:
    """Parse the first matching worksheet into a list of rows (lists of cell values).

    Empty trailing cells may be omitted. Raises ValueError on a bad or empty workbook.
    """
    if body is None or len(body) > MAX_BODY_BYTES:
        raise ValueError(f"xlsx body missing or larger than {MAX_BODY_BYTES} bytes")
    try:
        zf = zipfile.ZipFile(io.BytesIO(body))
    except zipfile.BadZipFile as exc:
        raise ValueError("not a valid xlsx workbook") from exc
    try:
        with zf:
            _check_sizes(zf)
            return _read_rows(zf, sheet_name)
    except ValueError:
        raise
    except (ET.ParseError, KeyError, zipfile.BadZipFile, EOFError, RuntimeError) as exc:
        raise ValueError(f"malformed xlsx workbook ({type(exc).__name__})") from None


def _read_rows(zf: zipfile.ZipFile, sheet_name: str | None) -> list[list]:
    reader = _MemberReader(zf)
    shared = _shared_strings(reader)
    sheets = _sheet_paths(reader)
    if not sheets:
        raise ValueError("xlsx has no worksheets")
    path = sheets[0][1]
    if sheet_name:
        for name, p in sheets:
            if name == sheet_name:
                path = p
                break
        else:
            raise ValueError(f"sheet {sheet_name!r} not found")
    root = ET.fromstring(reader.read(path))
    rows_out: list[list] = []
    for row in root.findall("m:sheetData/m:row", NS):
        cells = {}
        max_idx = -1
        for cell in row.findall("m:c", NS):
            ref = cell.attrib.get("r", "")
            m = _CELL_REF.match(ref)
            if not m:
                continue
            idx = _col_index(m.group(1))
            cells[idx] = _cell_value(cell, shared)
            max_idx = max(max_idx, idx)
        if max_idx < 0:
            rows_out.append([])
            continue
        rows_out.append([cells.get(i) for i in range(max_idx + 1)])
    return rows_out
