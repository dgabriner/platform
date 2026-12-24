"""Parse and check the listing form (post a deal, edit a deal).

    values, errors = listing_form.parse(request.form)
    if not errors:
        listing_form.apply(listing, values)

`values` holds one entry per Listing column in FIELDS: the clean typed value when the field is
fine, or the text the member typed when it is not (so the form can show it again). `errors`
maps a field name to short plain words. `as_text(values)` and `initial(listing)` give the text
the form inputs show.

Listing details and the delivery point are seen by every member before anyone reveals who
they are, so text with a phone number or an email address is refused.
"""
from __future__ import annotations

import datetime as dt
import re

from platform_app.apps.brokerage import access
from platform_app.apps.brokerage.constants import (
    DETAILS_MAX,
    ENERGY_TYPES,
    PRICE_MAX,
    PRICE_TYPES,
    QUANTITY_MAX,
    REGIONS,
    SHAPES,
    TERM_MONTHS_MAX,
    TOTAL_VALUE_MAX,
    UNITS,
)
from platform_app.core.numbers import NotFiniteError, parse_finite, parse_int

FIELDS = ("energy_type", "region", "state", "delivery_point", "quantity", "quantity_unit", "shape",
          "start_date", "term_months", "price", "price_type", "total_value", "details")

DELIVERY_POINT_MAX = 80
DATE_MIN = dt.date(2000, 1, 1)
DATE_MAX = dt.date(2100, 12, 31)
DEFAULT_PRICE_TYPE = "negotiable"

_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
_STATE = re.compile(r"[A-Z]{2}", re.ASCII)
# Commas only as thousands separators: 50,000 and 1,250,000.5 pass; 1,5 does not.
_GROUPED = re.compile(r"[+-]?\d{1,3}(,\d{3})+(\.\d*)?", re.ASCII)


def _values(choices) -> set[str]:
    return {v for v, _ in choices}


def _text(form, name) -> str:
    value = form.get(name)
    return value.strip() if isinstance(value, str) else ""


def number_text(raw: str, *, money: bool = False) -> str:
    """`raw` without thousands commas (and a leading $ for money), ready for parse_finite.
    Raises NotFiniteError when commas are not in thousands positions."""
    text = raw.strip()
    if money and text.startswith("$"):
        text = text[1:].strip()
    if "," in text:
        if not _GROUPED.fullmatch(text):
            raise NotFiniteError("bad commas", kind="invalid")
        text = text.replace(",", "")
    return text


def _number(raw, *, money, low, high, above_zero=False):
    """(number, None) or (None, error words) for an amount typed into the form."""
    example = "42.50" if money else "50,000"
    try:
        number = parse_finite(number_text(raw, money=money), field="amount")
    except NotFiniteError:
        return None, f"Enter a number, like {example}."
    number += 0.0  # -0 becomes 0
    if above_zero and number <= 0:
        return None, "Must be more than 0."
    if number < low:
        return None, "Cannot be negative."
    if number > high:
        return None, f"Too big. {high:,.0f} at most."
    return number, None


def parse_date(raw: str) -> dt.date | None:
    """A date from <input type=date> (YYYY-MM-DD) or None."""
    if not _ISO_DATE.fullmatch(raw or ""):
        return None
    try:
        return dt.date.fromisoformat(raw)
    except ValueError:
        return None


def parse(form) -> tuple[dict, dict]:
    """(values, errors) for a submitted listing form. See the module docstring."""
    values: dict = {}
    errors: dict = {}

    def choice(name, choices, message, default=None):
        raw = _text(form, name)
        if not raw and default is not None:
            raw = default
        values[name] = raw
        if raw not in _values(choices):
            errors[name] = message

    choice("energy_type", ENERGY_TYPES, "Pick an energy type.")
    choice("region", REGIONS, "Pick a region.")
    choice("quantity_unit", UNITS, "Pick a unit.")
    choice("shape", SHAPES, "Pick a shape.")
    choice("price_type", PRICE_TYPES, "Pick a price type.", default=DEFAULT_PRICE_TYPE)

    state = _text(form, "state").upper()
    values["state"] = state or None
    if state and not _STATE.fullmatch(state):
        errors["state"] = "Use 2 letters, like TX."

    point = _text(form, "delivery_point")
    values["delivery_point"] = point or None
    if len(point) > DELIVERY_POINT_MAX:
        errors["delivery_point"] = f"{DELIVERY_POINT_MAX} characters at most."
    elif access.contact_info_in(point):
        errors["delivery_point"] = access.CONTACT_INFO_ERROR

    raw = _text(form, "quantity")
    values["quantity"] = raw
    if not raw:
        errors["quantity"] = "Enter a quantity."
    else:
        number, problem = _number(raw, money=False, low=0, high=QUANTITY_MAX, above_zero=True)
        if problem:
            errors["quantity"] = problem
        else:
            values["quantity"] = number

    raw = _text(form, "start_date")
    values["start_date"] = raw
    if not raw:
        errors["start_date"] = "Pick a start date."
    else:
        day = parse_date(raw)
        if day is None:
            errors["start_date"] = "Use a real date."
        elif not DATE_MIN <= day <= DATE_MAX:
            errors["start_date"] = "Pick a date from 2000 to 2100."
        else:
            values["start_date"] = day

    raw = _text(form, "term_months")
    values["term_months"] = raw
    if not raw:
        errors["term_months"] = "Enter the term in months."
    else:
        try:
            values["term_months"] = parse_int(raw, min=1, max=TERM_MONTHS_MAX, field="term")
        except NotFiniteError:
            errors["term_months"] = f"Whole months, 1 to {TERM_MONTHS_MAX}."

    for name, high in (("price", PRICE_MAX), ("total_value", TOTAL_VALUE_MAX)):
        raw = _text(form, name)
        values[name] = raw or None
        if raw:
            number, problem = _number(raw, money=True, low=0, high=high)
            if problem:
                errors[name] = problem
            else:
                values[name] = number

    # MW is a rate (capacity), so MW x price is not a contract value: leave the total to the seller.
    if (values["total_value"] is None and isinstance(values["price"], float) and isinstance(values["quantity"], float)
            and values.get("quantity_unit") != "MW"):
        total = round(values["quantity"] * values["price"], 2)
        if total > TOTAL_VALUE_MAX:
            errors["total_value"] = "Quantity times price is too big. Check them."
        else:
            values["total_value"] = total

    details = form.get("details")
    details = details.replace("\r\n", "\n").strip() if isinstance(details, str) else ""
    values["details"] = details or None
    if len(details) > DETAILS_MAX:
        errors["details"] = f"{DETAILS_MAX:,} characters at most."
    elif access.contact_info_in(details):
        errors["details"] = access.CONTACT_INFO_ERROR

    return values, errors


def apply(listing, values: dict) -> None:
    """Copy clean values onto a Listing (call only when parse() found no errors)."""
    for name in FIELDS:
        setattr(listing, name, values[name])


def _number_text(value: float) -> str:
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    text = repr(value)
    if "e" in text or "E" in text:
        text = f"{value:.10f}".rstrip("0").rstrip(".")
    return text


def as_text(values: dict) -> dict:
    """The text each form input shows for `values` (clean or as typed)."""
    out = {}
    for name in FIELDS:
        value = values.get(name)
        if value is None:
            out[name] = ""
        elif isinstance(value, dt.date):
            out[name] = value.isoformat()
        elif isinstance(value, float):
            out[name] = _number_text(value)
        else:
            out[name] = str(value)
    return out


def initial(listing=None) -> dict:
    """Form text for a new deal (defaults) or for editing `listing`. A total that is just
    quantity times price shows blank, so changing the price updates it."""
    if listing is None:
        return as_text({"quantity_unit": "MWh", "shape": "", "price_type": DEFAULT_PRICE_TYPE})
    values = {name: getattr(listing, name) for name in FIELDS}
    if (listing.price is not None and listing.total_value is not None and listing.quantity is not None
            and listing.total_value == round(listing.quantity * listing.price, 2)):
        values["total_value"] = None
    return as_text(values)


# --- commitment: indicative, or firm for a stated time -------------------------------------------
FIRMNESS = (("indicative", "Indicative"), ("firm", "Firm"))
FIRM_FOR = (("1", "1 hour"), ("4", "4 hours"), ("24", "24 hours"), ("72", "3 days"), ("168", "7 days"))
KEEP = "keep"


def parse_commitment(form, now, listing=None) -> tuple[dict, dict]:
    """({"firmness", "firm_until", "firm_for"}, errors). Firm needs a time limit; "keep" keeps a
    listing's current limit while it is still running. The text is the poster's own statement."""
    firmness = _text(form, "firmness") or "indicative"
    firm_for = _text(form, "firm_for")
    values = {"firmness": firmness, "firm_for": firm_for, "firm_until": None}
    errors = {}
    if firmness not in _values(FIRMNESS):
        errors["firmness"] = "Pick indicative or firm."
    elif firmness == "firm":
        if firm_for == KEEP and listing is not None and listing.is_firm(now):
            values["firm_until"] = listing.firm_until
        elif firm_for in _values(FIRM_FOR):
            values["firm_until"] = now + dt.timedelta(hours=int(firm_for))
        else:
            errors["firm_for"] = "Say how long the terms stay firm."
    return values, errors


def apply_commitment(listing, values: dict) -> None:
    listing.firmness = values["firmness"] if values["firm_until"] is not None else "indicative"
    listing.firm_until = values["firm_until"]


def commitment_text(listing=None) -> dict:
    """What the commitment inputs show: a running firm limit can be kept as it is."""
    if listing is not None and listing.is_firm():
        return {"firmness": "firm", "firm_for": KEEP}
    return {"firmness": "indicative", "firm_for": ""}
