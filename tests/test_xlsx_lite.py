"""Stdlib xlsx reader used by the Pink Sheet connector."""
import os

from platform_app.core.connectors.xlsx_lite import read_sheet_rows

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "pinksheet", "monthly_sample.xlsx")


def test_reads_header_and_numeric_rows():
    with open(FIX, "rb") as fh:
        rows = read_sheet_rows(fh.read())
    assert rows[0][0] == "Date"
    assert "CRUDE_BRENT" in rows[0]
    assert rows[1][0] == "2023-01-01"
    brent_idx = rows[0].index("CRUDE_BRENT")
    assert isinstance(rows[1][brent_idx], (int, float))
    assert len(rows) == 31  # header + 30 months


def test_bad_bytes_raise():
    import pytest
    with pytest.raises(ValueError, match="not a valid xlsx"):
        read_sheet_rows(b"not-zip")


def _zip(members: dict) -> bytes:
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


def _sheet_xml(cells: str) -> str:
    return ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<sheetData><row r="1">{cells}</row></sheetData></worksheet>')


WB = ('<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
      '<sheets><sheet name="S" sheetId="1" r:id="rId1"/></sheets></workbook>')
RELS = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/></Relationships>')


def test_body_over_cap_is_refused_before_unzipping(monkeypatch):
    import pytest
    from platform_app.core.connectors import xlsx_lite
    monkeypatch.setattr(xlsx_lite, "MAX_BODY_BYTES", 1000)
    with pytest.raises(ValueError, match="larger than"):
        xlsx_lite.read_sheet_rows(b"PK" + b"\0" * 2000)


def test_zip_bomb_refused_from_directory_without_inflating(monkeypatch):
    """~200 MB of zeros deflates to ~195 KB; it must be refused by ZipInfo.file_size alone."""
    import time
    import zipfile

    import pytest
    from platform_app.core.connectors import xlsx_lite
    bomb = _zip({"xl/workbook.xml": WB, "xl/_rels/workbook.xml.rels": RELS,
                 "xl/worksheets/sheet1.xml": b"\0" * (200 * 1024 * 1024)})
    assert len(bomb) < 400 * 1024
    inflated = []
    real_read = zipfile.ZipFile.read
    monkeypatch.setattr(zipfile.ZipFile, "read",
                        lambda self, name, pwd=None: inflated.append(name) or real_read(self, name, pwd))
    t0 = time.monotonic()
    with pytest.raises(ValueError, match="too large when uncompressed"):
        xlsx_lite.read_sheet_rows(bomb)
    assert inflated == [] and time.monotonic() - t0 < 1.0


def test_total_uncompressed_cap(monkeypatch):
    import pytest
    from platform_app.core.connectors import xlsx_lite
    monkeypatch.setattr(xlsx_lite, "MAX_TOTAL_UNCOMPRESSED", 3000)
    body = _zip({"a.xml": b"x" * 2000, "b.xml": b"y" * 2000})   # each under the member cap
    with pytest.raises(ValueError, match="too large when uncompressed"):
        xlsx_lite.read_sheet_rows(body)


def test_column_past_xfd_refused():
    import pytest
    from platform_app.core.connectors.xlsx_lite import read_sheet_rows
    ok = _zip({"xl/workbook.xml": WB, "xl/_rels/workbook.xml.rels": RELS,
               "xl/worksheets/sheet1.xml": _sheet_xml('<c r="XFD1"><v>1</v></c>')})
    assert len(read_sheet_rows(ok)[0]) == 16384
    for ref in ("XFE1", "ZZZZZZ1"):
        body = _zip({"xl/workbook.xml": WB, "xl/_rels/workbook.xml.rels": RELS,
                     "xl/worksheets/sheet1.xml": _sheet_xml(f'<c r="{ref}"><v>1</v></c>')})
        with pytest.raises(ValueError, match="past XFD"):
            read_sheet_rows(body)


def test_malformed_workbooks_raise_value_error():
    import pytest
    from platform_app.core.connectors.xlsx_lite import read_sheet_rows
    cases = {
        "missing workbook.xml": _zip({"xl/other.xml": "<x/>"}),                       # KeyError
        "bad xml": _zip({"xl/workbook.xml": "<workbook><unclosed>"}),                 # ParseError
        "sheet missing": _zip({"xl/workbook.xml": WB, "xl/_rels/workbook.xml.rels": RELS}),
    }
    for label, body in cases.items():
        with pytest.raises(ValueError):
            read_sheet_rows(body)
