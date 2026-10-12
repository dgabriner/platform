"""Units for the Meal Planner (C8). Grams are the canonical amount everywhere (ingredients,
pantry, shopping list); other units are converted at the edge, when a form or API call comes in
and when a page shows an amount.

Mass units convert exactly. Volume units (cup, tbsp, tsp, ml, l, fl oz) and count units (each,
medium, slice, clove, ...) need the food's own FoodData Central portions: a cup of oats is 81 g,
a cup of milk 244 g. Without a matching portion the conversion fails with a clear error and the
caller asks for grams instead. Nothing is guessed.
"""
import re

from platform_app.core.numbers import NotFiniteError, parse_finite

MASS_G = {"g": 1.0, "kg": 1000.0, "mg": 0.001, "oz": 28.349523125, "lb": 453.59237}
VOLUME_ML = {"ml": 1.0, "l": 1000.0, "cup": 236.5882365, "tbsp": 14.78676478125, "tsp": 4.92892159375,
             "floz": 29.5735295625, "quart": 946.352946, "pint": 473.176473}
COUNT = ("each", "medium", "large", "small", "slice", "clove", "piece", "stalk", "bunch", "leaf", "fillet",
         "stick", "can", "container", "package", "serving", "pat")
ALIASES = {
    "": "g", "gram": "g", "grams": "g", "gr": "g", "kilogram": "kg", "kilograms": "kg", "kgs": "kg",
    "milligram": "mg", "milligrams": "mg", "ounce": "oz", "ounces": "oz", "pound": "lb", "pounds": "lb",
    "lbs": "lb", "milliliter": "ml", "milliliters": "ml", "millilitre": "ml", "liter": "l", "liters": "l",
    "litre": "l", "cups": "cup", "c": "cup", "tablespoon": "tbsp", "tablespoons": "tbsp", "tbs": "tbsp",
    "tbl": "tbsp", "teaspoon": "tsp", "teaspoons": "tsp", "fl oz": "floz", "fluid ounce": "floz",
    "fluid ounces": "floz", "quarts": "quart", "qt": "quart", "pints": "pint", "pt": "pint",
    "whole": "each", "ea": "each", "pieces": "piece", "pcs": "piece", "slices": "slice", "cloves": "clove",
    "stalks": "stalk", "leaves": "leaf", "fillets": "fillet", "sticks": "stick", "cans": "can",
    "servings": "serving",
}
UNITS = tuple(MASS_G) + tuple(VOLUME_ML) + COUNT   # what forms offer


class UnitError(ValueError):
    """The amount cannot be turned into grams (unknown unit, or no portion for this food)."""


def normalize_unit(unit: str | None) -> str:
    u = " ".join((unit or "").strip().lower().rstrip(".").split())
    return ALIASES.get(u, u)


def _label_words(label: str) -> list[str]:
    words = re.findall(r"[a-z]+", (label or "").lower())
    return [normalize_unit(w) for w in words]


def _label_unit(label: str) -> str | None:
    """The unit a FoodData Central portion label starts with ("cup, chopped" is a cup)."""
    text = (label or "").strip().lower()
    if text.startswith("fl oz"):
        return "floz"
    words = _label_words(text)
    return words[0] if words else None


def _portion_grams(portion) -> float | None:
    try:
        # finite-ok: portion amount and grams were stored by the finite FDC import
        amount = float(portion.get("amount") or 1.0)
        grams = float(portion["grams"])  # finite-ok: portion grams stored by the finite FDC import
    except (KeyError, TypeError, ValueError):
        return None
    if amount <= 0 or grams <= 0:
        return None
    return grams / amount


def _volume_portion(portions, unit):
    """(grams per one `unit`) from the first portion in that unit, else from any volume portion
    through its density."""
    for p in portions:
        if _label_unit(p.get("label")) == unit:
            g = _portion_grams(p)
            if g:
                return g
    for p in portions:
        lu = _label_unit(p.get("label"))
        if lu in VOLUME_ML:
            g = _portion_grams(p)
            if g:
                return g / VOLUME_ML[lu] * VOLUME_ML[unit]
    return None


def _count_portion(portions, unit):
    """Grams per piece from a portion whose label names the unit (medium, slice, clove, ...);
    "each" means a medium one. Labels that start with a mass or volume ("cup (4.86 large eggs)") never count. An exact
    label wins over one that starts with the word and says medium or regular ("slice, regular"
    before "slice, snack-size"), then any that starts with the word, then one that only contains
    it ("large" before "extra large")."""
    word = "medium" if unit == "each" else unit
    pieces = []
    for p in portions:
        label = (p.get("label") or "").split("(")[0]
        if _label_unit(label) in VOLUME_ML or _label_unit(label) in MASS_G:
            continue
        pieces.append((_label_words(label), p))
    for test in (lambda w: w == [word], lambda w: w[:1] == [word] and {"medium", "regular"} & set(w[1:]),
                 lambda w: w[:1] == [word], lambda w: word in w):
        for words, p in pieces:
            if test(words):
                g = _portion_grams(p)
                if g:
                    return g
    return None


def to_grams(quantity, unit: str | None, portions=None) -> float:
    """`quantity` of `unit` as grams for a food with these FDC `portions`. Raises UnitError."""
    try:
        q = parse_finite(quantity, field="quantity", allow_negative=False)
    except NotFiniteError as exc:
        text = str(exc)
        if "finite" in text or "must not be negative" in text:
            raise UnitError("quantity must be more than 0") from None
        raise UnitError("quantity must be a number") from None
    if q <= 0:
        raise UnitError("quantity must be more than 0")
    u = normalize_unit(unit)
    if u in MASS_G:
        return q * MASS_G[u]
    portions = list(portions or [])
    if u in VOLUME_ML:
        per = _volume_portion(portions, u)
    elif u in COUNT:
        per = _count_portion(portions, u)
    else:
        raise UnitError(f"unknown unit {unit!r}; use one of: {', '.join(UNITS)}")
    if per is None:
        known = ", ".join(p.get("label", "") for p in portions[:6]) or "none"
        raise UnitError(f"no FoodData Central portion converts {unit!r} to grams for this food "
                        f"(portions: {known}); enter the amount in grams")
    return q * per


def format_grams(grams) -> str:
    """Display edge: grams as "450 g" or "1.25 kg"."""
    if grams is None:
        return "-"
    g = float(grams)  # finite-ok: display of grams already stored on a finite column
    if abs(g) >= 1000:
        return f"{g / 1000:.2f} kg"
    if abs(g) < 10 and g != int(g):
        return f"{g:.1f} g"
    return f"{g:.0f} g"


def format_imperial(grams) -> str:
    """Display edge: grams as pounds (half a pound and up) or ounces, for the store."""
    if grams is None:
        return ""
    g = float(grams)  # finite-ok: display of grams already stored on a finite column
    if g >= MASS_G["lb"] / 2:
        return f"{g / MASS_G['lb']:.2f} lb"
    return f"{g / MASS_G['oz']:.1f} oz"
