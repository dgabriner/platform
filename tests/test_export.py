"""core.export (P3.3): formula escaping, cell formatting, column guard, filename, streaming."""
import csv
import io
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from platform_app.core.export import (
    FORMULA_PREFIXES, check_columns, csv_filename, csv_response, escape_cell, stream_rows,
)


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_formula_prefixes_get_a_leading_quote(prefix):
    assert escape_cell(f"{prefix}SUM(A1:A2)") == f"'{prefix}SUM(A1:A2)"


def test_formula_prefix_list_is_exactly_the_spec():
    assert set(FORMULA_PREFIXES) == {"=", "+", "-", "@", "\t", "\r"}


@pytest.mark.parametrize("text", ["plain", "a=b", "x-1", " =1", "", "'already"])
def test_safe_text_is_unchanged(text):
    assert escape_cell(text) == text


def test_typed_values_are_formatted_and_not_quoted():
    assert escape_cell(None) == ""
    assert escape_cell(True) == "true" and escape_cell(False) == "false"
    assert escape_cell(-122.2) == "-122.2"   # a real number, not user text
    assert escape_cell(-3) == "-3"
    assert escape_cell(date(2026, 10, 6)) == "2026-10-06"
    assert escape_cell(datetime(2026, 10, 6, 3, 4, 5)) == "2026-10-06T03:04:05Z"


def test_negative_number_as_text_is_still_quoted():
    assert escape_cell("-122.2") == "'-122.2"


class _Model:
    __name__ = "_Model"
    id = name = notes = workspace_id = api_token_hash = None


def test_check_columns_rejects_unknown_internal_and_secret_columns():
    assert check_columns(_Model, ["id", "name"]) == ("id", "name")
    for bad in (["nope"], ["workspace_id"], ["api_token_hash"], []):
        with pytest.raises(ValueError):
            check_columns(_Model, bad)


def test_filename_pattern(app):
    assert csv_filename("commodities", "commodities", date(2026, 10, 6)) == "commodities-commodities-2026-10-06.csv"
    with app.app_context():
        name = csv_filename("demo", "products")
    assert name.startswith("demo-products-") and name.endswith(".csv") and len(name) == len("demo-products-2026-10-06.csv")
    for bad in ('x"y', "A", "a/b", ""):
        with pytest.raises(ValueError):
            csv_filename(bad, "t", date(2026, 1, 1))


def test_stream_rows_header_then_escaped_rows():
    rows = [SimpleNamespace(id=1, name="=HYPERLINK(\"http://x\")", notes="a,b\nc")]
    text = "".join(stream_rows(("id", "name", "notes"), rows))
    parsed = list(csv.reader(io.StringIO(text)))
    assert parsed == [["id", "name", "notes"], ["1", "'=HYPERLINK(\"http://x\")", "a,b\nc"]]


def test_empty_rows_still_give_the_header():
    assert list(csv.reader(io.StringIO("".join(stream_rows(("id", "name"), []))))) == [["id", "name"]]


def test_response_headers(app):
    with app.test_request_context("/"):
        resp = csv_response(("id",), [], app="demo", table="products")
        assert resp.mimetype == "text/csv"
        cd = resp.headers["Content-Disposition"]
        assert cd.startswith('attachment; filename="demo-products-') and cd.endswith('.csv"')
        assert resp.headers["Cache-Control"] == "no-store"
        assert resp.headers["X-Content-Type-Options"] == "nosniff"
