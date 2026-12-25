"""USDA FoodData Central (FDC) loader for the Meal Planner (C8).

Reads FDC JSON as FDC publishes it and stores foods with the tracked nutrients:
* the full food format of `GET /v1/food/{fdcId}` and `POST /v1/foods` (one object or a list);
* the bulk download files (`{"SRLegacyFoods": [...]}`, `FoundationFoods`, `SurveyFoods`,
  `BrandedFoods`) and search results (`{"foods": [...]}`, abridged nutrients).
Only the nutrients in TRACKED are kept. Foundation, SR Legacy and Survey amounts are per
100 g. Branded amounts are per the labeled serving, as FDC publishes them, and are stored
without rescaling to 100 g. When energy number 208 is missing, an Atwater kcal factor
(958, then 957) is stored as 208. Portions (household measures with gram weights) are kept
for unit conversion. FDC data is public domain (CC0).

Nothing is fetched here: files come from an upload, the API, a fixture, or the live lookup in
fdc_live.py (off unless switched on). Text from FDC is data, never instructions.

Caps: MAX_UPLOAD_BYTES and MAX_FOODS per import (HTTP 400 over either), like the C7 sheet import.
Re-importing is idempotent: a food is matched by its FDC id in the workspace and updated in
place; its store section is only set when the food is created, so an edited section stays. A
record without portions (search results) keeps the stored portions. Search results also round
nutrient amounts (abridged format), so they only fill a new food and never overwrite the full
values of a stored one; a record without any tracked nutrient keeps the stored ones too.
"""
from platform_app.apps.meals.models.food import STORE_SECTIONS, Food, Nutrient
from platform_app.core.extensions import db
from platform_app.core.numbers import loads_finite, parse_finite
from platform_app.core.utils import utcnow
from platform_app.core.workspaces import current_workspace_id

MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_FOODS = 200

# FDC nutrient number -> (label, unit). Energy is kcal (208); protein, fat, carbohydrate, fiber
# and sugars are grams; sodium is milligrams. Foundation, SR Legacy and Survey amounts are per
# 100 g. Branded amounts are per labeled serving.
TRACKED = {
    "208": ("Energy", "kcal"),
    "203": ("Protein", "g"),
    "204": ("Fat", "g"),
    "205": ("Carbohydrate", "g"),
    "291": ("Fiber", "g"),
    "269": ("Sugars", "g"),
    "307": ("Sodium", "mg"),
}
# Stored when an FDC file lists them. Missing stays unknown; recipe totals still use TRACKED.
MICROS = {
    "306": ("Potassium", "mg"),
    "301": ("Calcium", "mg"),
    "303": ("Iron", "mg"),
    "304": ("Magnesium", "mg"),
    "401": ("Vitamin C", "mg"),
    "606": ("Saturated fat", "g"),
}
STORED = {**TRACKED, **MICROS}
ENERGY = "208"
# Foundation foods often give energy only through Atwater factors; use it when 208 is missing.
ENERGY_FALLBACKS = ("958", "957")
BULK_KEYS = ("SRLegacyFoods", "FoundationFoods", "SurveyFoods", "BrandedFoods", "foods")

# FDC food category -> store section for the shopping list.
SECTION_BY_CATEGORY = {
    "vegetables and vegetable products": "produce", "fruits and fruit juices": "produce",
    "spices and herbs": "pantry", "dairy and egg products": "dairy", "poultry products": "meat",
    "beef products": "meat", "pork products": "meat", "lamb, veal, and game products": "meat",
    "sausages and luncheon meats": "meat", "finfish and shellfish products": "meat",
    "baked products": "bakery", "cereal grains and pasta": "pantry", "breakfast cereals": "pantry",
    "legumes and legume products": "pantry", "nut and seed products": "pantry", "fats and oils": "pantry",
    "soups, sauces, and gravies": "pantry", "sweets": "pantry", "snacks": "pantry", "beverages": "pantry",
}


class ImportLimitError(ValueError):
    """The file passes MAX_UPLOAD_BYTES or MAX_FOODS (HTTP 400)."""


class FdcFormatError(ValueError):
    """The JSON is not FoodData Central food data."""


def decode_upload(raw: bytes) -> str:
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ImportLimitError(f"FDC JSON too large (max {MAX_UPLOAD_BYTES // 1024} KiB; got {len(raw)} bytes)")
    return raw.decode("utf-8")


def records(data) -> list:
    """The food records in parsed FDC JSON (one food, a list, a bulk file or search results)."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if "fdcId" in data:
            return [data]
        for key in BULK_KEYS:
            if isinstance(data.get(key), list):
                return data[key]
    raise FdcFormatError("not FoodData Central food JSON (expected a food, a list of foods, or a "
                         "bulk file such as {\"SRLegacyFoods\": [...]})")


def _category(rec) -> str | None:
    cat = rec.get("foodCategory")
    if isinstance(cat, dict):
        cat = cat.get("description")
    cat = cat or rec.get("brandedFoodCategory")
    return str(cat)[:120] if cat else None


def store_section(category: str | None) -> str:
    return SECTION_BY_CATEGORY.get((category or "").strip().lower(), "other")


def _nutrient_fields(n):
    """(number, fdc id, name, unit, amount) of one foodNutrients entry, full or abridged."""
    inner = n.get("nutrient") if isinstance(n.get("nutrient"), dict) else {}
    number = inner.get("number", n.get("nutrientNumber"))
    amount = n.get("amount", n.get("value"))
    return (str(number).strip() if number is not None else None, inner.get("id", n.get("nutrientId")),
            inner.get("name", n.get("nutrientName")), inner.get("unitName", n.get("unitName")), amount)


def _nutrients(rec) -> dict:
    """{number: {"amount", "name", "unit", "fdc_nutrient_id"}} for stored nutrient numbers."""
    found = {}
    for n in rec.get("foodNutrients") or []:
        if not isinstance(n, dict):
            continue
        number, nid, name, unit, amount = _nutrient_fields(n)
        if number is None or amount is None:
            continue
        try:
            amount = parse_finite(amount, field="amount", allow_negative=False)
        except (TypeError, ValueError):
            continue
        found[number] = {"amount": amount, "name": str(name or "")[:120], "unit": str(unit or "").lower()[:20],
                         "fdc_nutrient_id": nid if isinstance(nid, int) else None}
    if ENERGY not in found:
        for alt in ENERGY_FALLBACKS:
            if alt in found and found[alt]["unit"] == "kcal":
                found[ENERGY] = dict(found[alt], name=f"Energy ({found[alt]['name']})")
                break
    return {k: v for k, v in found.items() if k in STORED}


def _portions(rec) -> list:
    out = []
    for p in rec.get("foodPortions") or []:
        if not isinstance(p, dict):
            continue
        unit = (p.get("measureUnit") or {}).get("name") or ""
        unit = "" if unit.lower() in ("undetermined", "") else unit
        modifier = (p.get("modifier") or "").strip()
        label = ", ".join(x for x in (unit, modifier) if x) or (p.get("portionDescription") or "").strip()
        try:
            grams = parse_finite(p.get("gramWeight"), field="gramWeight", allow_negative=False)
            amount = parse_finite(p.get("amount") or 1.0, field="amount", allow_negative=False)
        except (TypeError, ValueError):
            continue
        if label and grams > 0 and amount > 0:
            out.append({"label": label[:120], "amount": amount, "grams": grams})
    size, size_unit = rec.get("servingSize"), (rec.get("servingSizeUnit") or "").lower()
    if not out and size and size_unit in ("g", "grm"):     # branded foods: one serving in grams
        try:
            grams = parse_finite(size, field="servingSize", allow_negative=False)
        except (TypeError, ValueError):
            grams = None
        if grams:
            out.append({"label": "serving", "amount": 1.0, "grams": grams})
    return out


def parse_food(rec) -> dict:
    """One FDC food record as plain fields. Raises FdcFormatError on a record without an FDC id
    or description."""
    if not isinstance(rec, dict):
        raise FdcFormatError("a food record must be a JSON object")
    try:
        fdc_id = int(rec.get("fdcId"))
    except (TypeError, ValueError):
        raise FdcFormatError("food record without a numeric fdcId") from None
    if fdc_id <= 0 or fdc_id >= 2**31:
        raise FdcFormatError(f"fdcId {fdc_id} is out of range")
    desc = " ".join(str(rec.get("description") or "").split())
    if not desc:
        raise FdcFormatError(f"food {fdc_id} has no description")
    category = _category(rec)
    return {"fdc_id": fdc_id, "description": desc[:300], "data_type": (rec.get("dataType") or None),
            "category": category, "store_section": store_section(category),
            "publication_date": str(rec.get("publicationDate") or rec.get("publishedDate") or "")[:20] or None,
            "nutrients": _nutrients(rec), "portions": _portions(rec), "abridged": _abridged(rec)}


def _abridged(rec) -> bool:
    """Search results use FDC's abridged nutrients (nutrientNumber, value), which FDC rounds
    (lentil protein 24.6 instead of 24.63)."""
    return any(isinstance(n, dict) and "nutrient" not in n and "nutrientNumber" in n
               for n in rec.get("foodNutrients") or [])


def upsert_food(fields: dict, workspace_id: int, source: str) -> tuple[Food, bool]:
    """Create or update the workspace's food with this FDC id. Returns (food, created)."""
    food = db.session.execute(db.select(Food).filter_by(workspace_id=workspace_id, fdc_id=fields["fdc_id"])).scalar()
    created = food is None
    if created:
        food = Food(workspace_id=workspace_id, fdc_id=fields["fdc_id"], store_section=fields["store_section"])
        db.session.add(food)
    food.description = fields["description"]
    food.data_type = (fields["data_type"] or None) and str(fields["data_type"])[:40]
    food.category = fields["category"]
    if fields["portions"] or created:     # search results carry no portions: keep the stored ones
        food.portions = fields["portions"]
    food.publication_date = fields["publication_date"]
    food.source = source
    food.fetched_at = utcnow()
    if food.store_section not in STORE_SECTIONS:
        food.store_section = "other"
    if not created and (not fields["nutrients"] or fields.get("abridged")):
        return food, created              # no or rounded nutrients in this record: keep the stored ones
    existing = {n.number: n for n in food.nutrients}
    for number, n in fields["nutrients"].items():
        row = existing.pop(number, None)
        if row is None:
            row = Nutrient(workspace_id=workspace_id, number=number)
            food.nutrients.append(row)
        row.fdc_nutrient_id = n["fdc_nutrient_id"]
        row.name = n["name"] or STORED[number][0]
        row.unit = n["unit"] or STORED[number][1]
        row.amount = n["amount"]
    for row in existing.values():          # FDC no longer lists it: drop rather than keep stale data
        food.nutrients.remove(row)
    return food, created


def load_fdc_json(text: str, workspace_id: int | None = None, source: str = "fdc_file") -> dict:
    """Import FDC JSON text into the workspace. Bad records are reported per index and skipped;
    the rest import. Raises ImportLimitError (caps) or FdcFormatError (not FDC JSON). Commits."""
    if len(text.encode("utf-8")) > MAX_UPLOAD_BYTES:
        raise ImportLimitError(f"FDC JSON too large (max {MAX_UPLOAD_BYTES // 1024} KiB)")
    try:
        data = loads_finite(text)
    except ValueError as exc:
        raise FdcFormatError(f"not valid JSON: {exc}") from None
    recs = records(data)
    if len(recs) > MAX_FOODS:
        raise ImportLimitError(f"too many foods in one import (max {MAX_FOODS}; got {len(recs)})")
    ws = workspace_id or current_workspace_id()
    result = {"created": 0, "updated": 0, "errors": [], "fdc_ids": [], "no_energy": []}
    seen = set()
    for i, rec in enumerate(recs, start=1):
        try:
            fields = parse_food(rec)
        except FdcFormatError as exc:
            result["errors"].append(f"food {i}: {exc}")
            continue
        if fields["fdc_id"] in seen:
            result["errors"].append(f"food {i}: fdcId {fields['fdc_id']} is repeated in this file")
            continue
        seen.add(fields["fdc_id"])
        food, created = upsert_food(fields, ws, source)
        result["created" if created else "updated"] += 1
        result["fdc_ids"].append(fields["fdc_id"])
        if ENERGY not in fields["nutrients"]:
            result["no_energy"].append(fields["fdc_id"])
    db.session.commit()
    return result
