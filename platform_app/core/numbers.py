"""Finite number parsing for user, CSV and JSON input.

Plain ``float()`` accepts "nan", "inf", "Infinity" and overflows "1e400" to inf, and
``json.loads`` accepts bare NaN and Infinity. Those values then break sorts, sums, ratios
and charts. Parse every number that comes from a person, a file or an outside service
with the helpers here (spec: docs/specs/finite-parse.md):

- ``parse_finite(value, field=...)`` for form fields, CSV cells and query strings.
- ``parse_int(value, field=...)`` for whole numbers with inclusive bounds.
- ``Finite()`` as a WTForms validator on every FloatField and DecimalField.
- ``loads_finite(text)`` instead of ``json.loads`` on uploaded or external JSON.
- ``finite_or_skip(value)`` when one bad observation should be dropped, not stored.

``'1e-400'`` underflows to 0.0. That result is finite, so ``parse_finite`` and
``loads_finite`` return 0.0. They refuse nan, inf and overflow such as ``'1e400'``.

``scripts/check_finite.py`` (``make finite-check``) flags new bare ``float(`` calls.
"""
import json
import logging
import math
import re
from decimal import Decimal

from wtforms.validators import ValidationError

__all__ = ["NotFiniteError", "parse_finite", "parse_int", "is_finite_number", "Finite",
           "loads_finite", "finite_or_skip", "finite"]

log = logging.getLogger("platform.numbers")
# JSON integers at or under this absolute value are kept. One past it is refused.
_MAX_JSON_INT = 2 ** 63


class NotFiniteError(ValueError):
    """A number from input is missing, not a number, not finite, or out of bounds.

    Subclasses ValueError so existing ``except ValueError`` form handlers show the message.
    ``str(err)`` is a plain sentence that names the field, fit for a flash or a CSV line error.
    """

    def __init__(self, message, *, field=None, value=None, kind=None):
        super().__init__(message)
        self.field = field
        self.value = value
        self._kind = kind

    @property
    def kind(self):
        """``nonfinite`` (nan, inf, overflow), ``bounds``, ``required`` or ``invalid``."""
        if self._kind:
            return self._kind
        msg = str(self)
        if "finite" in msg or "2**63" in msg:
            return "nonfinite"
        if "required" in msg:
            return "required"
        if "at least" in msg or "at most" in msg or "negative" in msg:
            return "bounds"
        return "invalid"


def _fmt(bound):
    return f"{bound:g}" if isinstance(bound, float) else str(bound)


def _check_bounds(number, *, min, max, allow_negative, label, value):
    if not allow_negative and number < 0:
        raise NotFiniteError(f"{label} must not be negative", field=label, value=value)
    if min is not None and number < min:
        raise NotFiniteError(f"{label} must be at least {_fmt(min)}", field=label, value=value)
    if max is not None and number > max:
        raise NotFiniteError(f"{label} must be at most {_fmt(max)}", field=label, value=value)


def is_finite_number(value) -> bool:
    """True for an int, float or Decimal that is finite and still finite as a float.

    Decimal("1e400") is a finite Decimal but becomes inf in a Float column, so it is refused.
    """
    if isinstance(value, bool):
        return False
    if isinstance(value, Decimal):
        if not value.is_finite():
            return False
        return math.isfinite(float(value))  # finite-ok: Decimal already checked, catches 1e400
    if isinstance(value, (int, float)):
        return math.isfinite(value)
    return False


# Plain ASCII decimal only: float() would also take '1_000' and non-ASCII digits like '١٢'.
_NUMBER_RE = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", re.ASCII)


def parse_finite(value, *, min=None, max=None, allow_negative=True, field=None) -> float:
    """Return ``value`` as a finite float or raise NotFiniteError naming ``field``.

    Accepts str (whitespace stripped), int, float and Decimal. Refuses None, "", text that is
    not a number, nan, inf, -inf, Infinity and anything that overflows a float (1e400).
    ``'1e-400'`` underflows and becomes 0.0. That result is finite, so it is returned.
    ``min``/``max`` are inclusive. ``allow_negative=False`` refuses values below 0.
    """
    label = field or "value"
    if value is None or isinstance(value, bool):
        raise NotFiniteError(f"{label} is required" if value is None else f"{label} must be a number",
                             field=label, value=value)
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", errors="replace")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise NotFiniteError(f"{label} is required", field=label, value=value)
        if not _NUMBER_RE.fullmatch(text):
            bare = text.lstrip("+-").lower()
            kind = "a finite number" if bare in ("nan", "inf", "infinity") else "a number"
            raise NotFiniteError(f"{label} must be {kind}", field=label, value=value)
        try:
            number = float(text)  # finite-ok: checked with math.isfinite below
        except ValueError:
            raise NotFiniteError(f"{label} must be a number", field=label, value=value) from None
    elif isinstance(value, Decimal):
        if not value.is_finite():
            raise NotFiniteError(f"{label} must be a finite number", field=label, value=value)
        number = float(value)  # finite-ok: checked with math.isfinite below
    elif isinstance(value, (int, float)):
        try:
            number = float(value)  # finite-ok: checked with math.isfinite below
        except OverflowError:  # a huge int
            raise NotFiniteError(f"{label} must be a finite number", field=label, value=value) from None
    else:
        raise NotFiniteError(f"{label} must be a number", field=label, value=value)
    if not math.isfinite(number):
        raise NotFiniteError(f"{label} must be a finite number", field=label, value=value)
    _check_bounds(number, min=min, max=max, allow_negative=allow_negative, label=label, value=value)
    return number


_WHOLE_RE = re.compile(r"[+-]?\d+", re.ASCII)


def parse_int(value, *, min=None, max=None, allow_negative=True, field=None) -> int:
    """Return ``value`` as a whole number inside inclusive bounds, or raise NotFiniteError.

    Accepts str (whitespace stripped, optional sign, digits only) and int. Refuses bool,
    floats, empty text, decimals, exponents, nan and inf. ``min`` and ``max`` are inclusive.
    """
    label = field or "value"
    if value is None or isinstance(value, bool):
        raise NotFiniteError(f"{label} is required" if value is None else f"{label} must be a whole number",
                             field=label, value=value)
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise NotFiniteError(f"{label} is required", field=label, value=value)
        if not _WHOLE_RE.fullmatch(text):
            bare = text.lstrip("+-").lower()
            if bare in ("nan", "inf", "infinity"):
                raise NotFiniteError(f"{label} must be a finite number", field=label, value=value)
            raise NotFiniteError(f"{label} must be a whole number", field=label, value=value)
        number = int(text)
    else:
        raise NotFiniteError(f"{label} must be a whole number", field=label, value=value)
    _check_bounds(number, min=min, max=max, allow_negative=allow_negative, label=label, value=value)
    return number


def finite_or_skip(value, *, field="value", source=""):
    """``parse_finite(value)``, or None when the value is nan, inf or overflow.

    The skip is logged and the value is not returned, so a caller can drop that row and
    keep the rest. Text that is not a number still raises NotFiniteError. ``'1e-400'``
    becomes 0.0 and is kept.
    """
    try:
        return parse_finite(value, field=field)
    except NotFiniteError as err:
        if err.kind != "nonfinite":
            raise
        log.warning("%s: skipped non-finite value", source or field)
        return None


class Finite:
    """WTForms validator: the field's number is finite and inside the optional bounds.

    Works for FloatField (float data) and DecimalField (Decimal data). Empty data (None) is
    left to Optional/InputRequired. A field whose text did not parse already has its own error.
    """

    field_flags = {}

    def __init__(self, min=None, max=None, allow_negative=True, message=None):
        self.min = min
        self.max = max
        self.allow_negative = allow_negative
        self.message = message

    def __call__(self, form, field):
        data = field.data
        if data is None:
            return
        label = str(field.label.text) if getattr(field, "label", None) else field.name
        if not is_finite_number(data):
            raise ValidationError(self.message or f"{label} must be a finite number")
        try:
            # finite-ok: is_finite_number above already refused nan, inf and overflow
            _check_bounds(float(data), min=self.min, max=self.max,
                          allow_negative=self.allow_negative, label=label, value=data)
        except NotFiniteError as err:
            raise ValidationError(self.message or str(err)) from None


def _refuse_constant(name):
    raise NotFiniteError(f"JSON contains {name}, which is not a finite number")


def _finite_float(text):
    number = float(text)  # finite-ok: checked with math.isfinite below
    # '1e-400' underflows to 0.0. 0.0 is finite, so it is kept.
    if not math.isfinite(number):
        raise NotFiniteError(f"JSON number {text[:40]} is too large to be finite")
    return number


def _finite_int(text):
    """Refuse a JSON integer whose absolute value is over 2**63."""
    if len(text) > 20:
        raise NotFiniteError("JSON integer is over 2**63")
    try:
        number = int(text)
    except ValueError:
        raise NotFiniteError("JSON integer is not a whole number") from None
    if number > _MAX_JSON_INT or number < -_MAX_JSON_INT:
        raise NotFiniteError("JSON integer is over 2**63")
    return number


def loads_finite(text, **kwargs):
    """``json.loads`` that refuses NaN, Infinity, -Infinity, float overflow and huge ints.

    Refuses integers whose absolute value is over 2**63. ``1e-400`` underflows to 0.0 and
    is kept, because 0.0 is finite. 1e400 is refused. Raises NotFiniteError (a ValueError).
    Malformed JSON still raises json.JSONDecodeError, which is also a ValueError, so one
    ``except ValueError`` handles both.
    """
    kwargs.setdefault("parse_constant", _refuse_constant)
    kwargs.setdefault("parse_float", _finite_float)
    kwargs.setdefault("parse_int", _finite_int)
    return json.loads(text, **kwargs)


def finite(value):
    """A finite float, or None. NaN, infinities, blanks and text are refused (no raise).

    For app calculations that read already stored values and want to skip bad ones.
    """
    try:
        return parse_finite(value)
    except NotFiniteError:
        return None
