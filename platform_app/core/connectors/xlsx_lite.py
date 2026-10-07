"""Minimal OOXML (.xlsx) reader for connector fixtures and the Pink Sheet workbook.

Stdlib only (zipfile + ElementTree). Supports inlineStr and shared-string cells, and
plain numeric values. Enough for a single sheet of monthly commodity columns; not a
general spreadsheet library. Prefer this over adding openpyxl.
"""
from __future__ import annotations

import re
import zipfile
from xml.etree import ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_CELL_REF = re.compile(r"^([A-Z]+)(\d+)$")


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _shared_strings(zf: zipfile.ZipFile) -> list[str]:
    try:
        raw = zf.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    root = ET.fromstring(raw)
    out = []
    for si in root.findall("m:si", NS):
        texts = [t.text or "" for t in si.findall(".//m:t", NS)]
        out.append("".join(texts))
    return out


def _sheet_paths(zf: zipfile.ZipFile) -> list[tuple[str, str]]:
    """Return [(sheet_name, zip_path), ...] in workbook order."""
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    try:
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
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
    # number or general
    text = v.text.strip()
    try:
        if "." in text or "e" in text.lower():
            return float(text)
        return int(text)
    except ValueError:
        return text


def read_sheet_rows(body: bytes, *, sheet_name: str | None = None) -> list[list]:
    """Parse the first matching worksheet into a list of rows (lists of cell values).

    Empty trailing cells may be omitted. Raises ValueError on a bad or empty workbook.
    """
    try:
        zf = zipfile.ZipFile(__import__("io").BytesIO(body))
    except zipfile.BadZipFile as exc:
        raise ValueError("not a valid xlsx workbook") from exc
    with zf:
        shared = _shared_strings(zf)
        sheets = _sheet_paths(zf)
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
        root = ET.fromstring(zf.read(path))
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
