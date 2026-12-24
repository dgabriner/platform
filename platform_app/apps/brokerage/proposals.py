"""Structured proposals: parse the terms form, compare revisions, and say what a viewer may do.

    values, errors = proposals.parse(request.form, room)
    rows = proposals.compare(previous, current)   # [(label, now_text, was_text_or_None), ...]

A proposal copies the listing's terms as its starting point (`initial(room)`), and the author
changes what they want to put forward. Conditions are free text, seen by the other side before
anyone reveals who they are, so a phone number or an email address is refused there as well.
"""
from __future__ import annotations

import datetime as dt

from platform_app.apps.brokerage import access, listing_form, present
from platform_app.apps.brokerage.constants import (
    PRICE_MAX,
    PRICE_TYPES,
    QUANTITY_MAX,
    SHAPES,
    TERM_MONTHS_MAX,
    label,
)
from platform_app.core.numbers import NotFiniteError, parse_int
from platform_app.core.utils import utcnow

FIRMNESS = (("indicative", "Indicative"), ("firm", "Firm"))
PRICE_TYPES_TERMS = tuple((v, t) for v, t in PRICE_TYPES if v in ("fixed", "index"))  # terms carry a price
CONDITIONS_MAX = 1000
FIRM_HOURS = (("1", "1 hour"), ("4", "4 hours"), ("24", "24 hours"), ("72", "3 days"), ("168", "7 days"))
FIELDS = ("quantity", "price", "price_type", "start_date", "term_months", "shape", "firmness",
          "expires_in", "conditions")
PRINCIPALS = ("buyer", "seller")


def initial(room, last=None) -> dict:
    """Form text for a new proposal: the latest revision's terms, else the listing's."""
    src = last or room.listing
    return {
        "quantity": f"{src.quantity:,.10g}",
        "price": "" if src.price is None else f"{src.price:.10g}",
        "price_type": src.price_type if src.price_type in {v for v, _ in PRICE_TYPES_TERMS} else "fixed",
        "start_date": src.start_date.isoformat(),
        "term_months": str(src.term_months),
        "shape": src.shape or "",
        "firmness": getattr(last, "firmness", "indicative") or "indicative",
        "expires_in": "24",
        "conditions": "",
    }


def parse(form, room, now=None) -> tuple[dict, dict]:
    """(values, errors) for a submitted proposal. Units come from the listing, never the form."""
    now = now or utcnow()
    values: dict = {"quantity_unit": room.listing.quantity_unit}
    errors: dict = {}

    def text(name):
        raw = form.get(name)
        return raw.strip() if isinstance(raw, str) else ""

    raw = text("quantity")
    values["quantity"] = raw
    number, problem = listing_form._number(raw, money=False, low=0, high=QUANTITY_MAX, above_zero=True) \
        if raw else (None, "Enter a quantity.")
    if problem:
        errors["quantity"] = problem
    else:
        values["quantity"] = number

    price_type = text("price_type") or "fixed"
    values["price_type"] = price_type
    if price_type not in {v for v, _ in PRICE_TYPES_TERMS}:
        errors["price_type"] = "Pick fixed price or index plus adder."

    raw = text("price")
    values["price"] = raw or None
    if raw:
        number, problem = listing_form._number(raw, money=True, low=0, high=PRICE_MAX)
        if problem:
            errors["price"] = problem
        else:
            values["price"] = number
    else:
        errors["price"] = "Terms need a price (the adder for index pricing)."

    raw = text("start_date")
    values["start_date"] = raw
    day = listing_form.parse_date(raw)
    if day is None:
        errors["start_date"] = "Pick a start date."
    elif not listing_form.DATE_MIN <= day <= listing_form.DATE_MAX:
        errors["start_date"] = "Pick a date from 2000 to 2100."
    else:
        values["start_date"] = day

    raw = text("term_months")
    values["term_months"] = raw
    try:
        values["term_months"] = parse_int(raw, min=1, max=TERM_MONTHS_MAX, field="term")
    except NotFiniteError:
        errors["term_months"] = f"Whole months, 1 to {TERM_MONTHS_MAX}."

    shape = text("shape")
    values["shape"] = shape
    if shape not in {v for v, _ in SHAPES}:
        errors["shape"] = "Pick a profile."

    firmness = text("firmness") or "indicative"
    values["firmness"] = firmness
    if firmness not in {v for v, _ in FIRMNESS}:
        errors["firmness"] = "Pick indicative or firm."

    hours = text("expires_in")
    values["expires_in"] = hours
    values["expires_at"] = None
    if hours:
        if hours not in {v for v, _ in FIRM_HOURS}:
            errors["expires_in"] = "Pick how long the terms stand."
        else:
            values["expires_at"] = now + dt.timedelta(hours=int(hours))
    elif firmness == "firm":
        errors["expires_in"] = "Firm terms need a time limit."

    conditions = form.get("conditions")
    conditions = conditions.replace("\r\n", "\n").strip() if isinstance(conditions, str) else ""
    values["conditions"] = conditions or None
    if len(conditions) > CONDITIONS_MAX:
        errors["conditions"] = f"{CONDITIONS_MAX:,} characters at most."
    elif not room.revealed and access.contact_info_in(conditions):
        errors["conditions"] = access.CONTACT_INFO_ERROR
    return values, errors


def term_rows(p) -> list[tuple[str, str]]:
    """(label, text) for each commercial term of a proposal, in reading order."""
    unit = present.price_unit(p)
    price = present.unit_price(p)
    end = _end(p.start_date, p.term_months)
    rows = [
        ("Volume", f"{p.quantity:,.10g} {p.quantity_unit}"),
        ("Price", f"{price} per {unit}" if price else label(PRICE_TYPES, p.price_type, p.price_type)),
        ("Pricing", label(PRICE_TYPES, p.price_type, p.price_type)),
        ("Delivery", f"{p.start_date:%b %Y} to {end:%b %Y}"),
        ("Term", f"{p.term_months} {'month' if p.term_months == 1 else 'months'}"),
    ]
    if p.shape:
        rows.append(("Profile", label(SHAPES, p.shape, p.shape)))
    return rows


def compare(previous, current) -> list[tuple[str, str, str | None]]:
    """Each term of `current` with what it was in `previous` when it changed (else None)."""
    before = dict(term_rows(previous)) if previous is not None else {}
    out = []
    for name, text in term_rows(current):
        was = before.get(name)
        out.append((name, text, was if previous is not None and was != text else None))
    return out


def _end(start: dt.date, months: int) -> dt.date:
    """The first day of the last delivery month."""
    index = start.year * 12 + start.month - 1 + max(months, 1) - 1
    return dt.date(index // 12, index % 12 + 1, 1)
