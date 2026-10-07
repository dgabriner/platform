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
