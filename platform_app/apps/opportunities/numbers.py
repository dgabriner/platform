"""Money amounts for opportunities, parsed with core.numbers.parse_finite.

Only the money punctuation a spreadsheet adds ("$" and thousands commas) is stripped here.
Everything else (blanks, text, NaN, infinities, overflow, negatives) is refused by core.
"""
from platform_app.core.numbers import parse_finite


def parse_amount(raw, *, field="amount"):
    """Return a finite float of 0 or more. Raises ValueError (core NotFiniteError) otherwise."""
    if isinstance(raw, str):
        raw = raw.strip().replace(",", "").replace("$", "").strip()
    return parse_finite(raw, allow_negative=False, field=field)
