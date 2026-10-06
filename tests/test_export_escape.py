"""P3.6: formula escaping looks past leading whitespace and treats | as risky (Reviewer Low on
P3.3). The quote is added in front of the original text, which is kept as is."""
import pytest

from platform_app.core.export import escape_cell


@pytest.mark.parametrize("text", [
    ' =HYPERLINK("http://x","y")',
    " =1",           # moved here from the P3.3 safe list (test-change)
    "\t=1",
    "\r=1",
    "|cmd",
    "  @x",
    "\n+1",
    "\u00a0=1",       # no-break space is whitespace too
    "\u2003-2",       # em space
    " | pipe",
    "-5",
])
def test_risky_text_gets_quote_and_keeps_original(text):
    assert escape_cell(text) == "'" + text


def test_leading_tab_or_cr_is_quoted_even_with_safe_rest():
    assert escape_cell("\tplain") == "'\tplain"
    assert escape_cell("\rplain") == "'\rplain"


@pytest.mark.parametrize("text", [" plain", "  word with spaces", "a|b", "x=1", "\nplain", ""])
def test_safe_text_stays_unquoted(text):
    assert escape_cell(text) == text


def test_typed_values_are_not_quoted():
    from datetime import date, datetime
    from decimal import Decimal
    assert escape_cell(-5) == "-5"
    assert escape_cell(-122.25) == "-122.25"
    assert escape_cell(Decimal("-1.5")) == "-1.5"
    assert escape_cell(True) == "true"
    assert escape_cell(date(2026, 10, 6)) == "2026-10-06"
    assert escape_cell(datetime(2026, 10, 6, 1, 2, 3)) == "2026-10-06T01:02:03Z"


def test_whitespace_only_text_is_left_alone():
    assert escape_cell("   ") == "   "
