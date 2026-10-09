# Finite number parsing (finite-parse)

## What
One core way to turn input into a number that is always finite, plus a gate that stops new
code from skipping it.

- `platform_app/core/numbers.py`
  - `parse_finite(value, *, min=None, max=None, allow_negative=True, field=None) -> float`.
    Strips whitespace. Refuses None, empty, text that is not a number, nan, inf, -inf,
    Infinity and overflow (1e400 becomes inf in `float()`). Enforces inclusive bounds. Raises
    `NotFiniteError`, a `ValueError` subclass whose message names the field, for example
    "price must be a finite number", "acreage must be at least 0", "budget is required".
    Accepts str, int, float and Decimal (a Decimal that overflows a float is refused).
  - `Finite(min=None, max=None, allow_negative=True, message=None)`: WTForms validator for
    FloatField and DecimalField. Blank data is left to `Optional()` or `InputRequired()`.
  - `loads_finite(text)`: `json.loads` with `parse_constant` refusing NaN, Infinity and
    -Infinity and `parse_float` refusing overflow. Malformed JSON still raises
    `json.JSONDecodeError`, also a `ValueError`.
- Core callers moved onto it in this branch: `core/ui/forms.optional_float` (every HTML form
  number in projects, realestate, commodities, demo, portfolio and alerts) and
  `core/alerts/rules.validate_rule`. The admin converter (`core/admin/converter.py`) attaches
  `Finite()` to every FloatField and DecimalField it builds (Float family and Numeric), so
  admin refuses nan and inf on every model.
- `platform_app/core/testing.py`: `BAD_NUMBERS` (nan, NaN, inf, -inf, Infinity, -Infinity,
  1e400, -1e400, "", "  ", abc) and `BAD_JSON` for parametrized tests in any app.
- `scripts/check_finite.py`, run by `make finite-check` and by `make check`. It flags:
  1. `float` rule: a bare `float(x)` in `platform_app/apps/**` or `platform_app/core/**`
     (tests, conftest.py and `core/numbers.py` excluded; `float("inf")` style literals and
     `float()` are fine).
  2. `field` rule: a `FloatField(...)` or `DecimalField(...)` call whose `validators=` has no
     `Finite(...)`.
  3. `json` rule: `json.loads(` or `json.load(` in `platform_app/apps/**`.
  A hit is allowed when its line, or a comment-only line right above it, has
  `# finite-ok: <reason>`. The reason is required. Every other hit must be in
  `scripts/finite_baseline.txt`.

## Why
A bare `float()` let nan, inf or 1e400 into stored numbers four times in two days, each one
found by hand in review:
1. L1 admin: Flask-Admin FloatField accepted "nan" and "inf" on every Float column.
2. L4 portfolio CSV import: `float(qty)` accepted nan and inf for quantity.
3. C8 meals `fdc.py`: `json.loads` accepts bare NaN and Infinity in FoodData Central JSON.
4. PR #7 realestate `import_listings._money` and `_acres`: "nan", "inf" and "1e400" passed the
   `< 0` check and broke the shortlist sort, price per acre and the deal calculator.
nan compares false with everything, so a `< 0` or `> max` check never catches it.

## The rule
Parse every number that comes from a person, a CSV or sheet, a query string or outside JSON
with `parse_finite()` (or `Finite()` on a WTForms field, or `loads_finite()` for JSON), never
a bare `float()`. Test every number input with `BAD_NUMBERS` from
`platform_app.core.testing`, plus "-1" where negatives are invalid. A `float()` on a value that
is already a finite number (a Float column, a Decimal from the database, a config default)
gets `# finite-ok: <reason>` instead. Skills mirrors this paragraph into AGENTS.md and
`.cursor/rules`.

## How apps migrate
- Form views: keep `optional_float(name)`; it is already finite. For a required number use
  `parse_finite(request.form.get(name), field=name, min=..., max=...)`.
- CSV and sheet importers: replace `float(cell)` with `parse_finite(cell, field=column,
  allow_negative=False, max=...)` and turn `NotFiniteError` into the per-line error you already
  report (`str(err)` is fit to show).
- WTForms: `FloatField("Price", validators=[Optional(), Finite(allow_negative=False)])`.
- JSON from uploads or outside services: `loads_finite(body)` instead of `json.loads(body)`.
- Tests: `@pytest.mark.parametrize("bad", BAD_NUMBERS)` against every parser and form route.

## Baseline (shrink only)
`scripts/finite_baseline.txt` holds the 82 hits on main at 1aab932 (53 in apps, 29 in core), one
`path<TAB>rule<TAB>stripped line` per hit, matched by content so line moves do not matter and
each entry covers one occurrence. Most are `float()` on values already read from Float columns,
not raw input; some are real input paths (portfolio `import_csv.py`, `import_transactions.py`,
realestate `import_sheet.py`, the connectors). To shrink it, fix one hit (parse_finite,
Finite(), loads_finite, or `# finite-ok: <reason>` when the value is not input), then delete
its line or run `python scripts/check_finite.py --write-baseline` and check the diff only
removes lines. A fixed entry is reported as "no longer match" but does not fail the gate.
`--list` prints every hit with line numbers. Never add lines to let new code through.

## Binary size gate
`scripts/check_binary_size.py` (`make binary-size`, part of `make check`) fails when a file
from `git ls-files` (size read from the working tree) is binary (a NUL byte in its first 8 KiB)
and over 1 MiB, or is a png, jpg, jpeg, gif or webp under `docs/` over 200 KiB. Known violators
go in `scripts/binary_size_baseline.txt` as `path<TAB>rule<TAB>bytes`; a baselined file passes
only while it stays at or under that size. The baseline is empty on main at 1aab932.

## Acceptance
- `tests/test_numbers.py`, `tests/test_check_finite.py`, `tests/test_check_binary_size.py` and
  the Finite tests in `tests/test_admin_float_fields.py` pass on SQLite and Postgres.
- `make finite-check` and `make binary-size` pass on the tree with their baselines.
