"""/api/v1/foods: FoodData Central foods of the current workspace (C8): list, read, set the store
section, delete an unused food, import FDC JSON (caps as the page), and the live lookup (off
unless MEALS_FDC_LIVE=1 and FDC_API_KEY are set). Token scopes foods:read, foods:write."""
from flask import request
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate
from sqlalchemy.orm import selectinload

from platform_app.apps.meals import fdc, fdc_live
from platform_app.apps.meals.edits import EditError, InUse, delete_food, set_section
from platform_app.apps.meals.models.food import STORE_SECTIONS, Food
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.connectors.base import ConnectorError, NotConfigured, NotFound
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint("meal_foods_api", __name__, url_prefix="/api/v1/foods",
                description="Meal Planner foods from USDA FoodData Central (read: viewer, write: member, "
                            "delete: admin; token scopes: foods:read, foods:write)")


class MealNutrientSchema(Schema):
    number = fields.String()
    name = fields.String()
    unit = fields.String()
    amount = fields.Float(metadata={"description": "stored FDC amount: per 100 g, or per labeled serving when branded"})


class MealPortionSchema(Schema):
    label = fields.String()
    amount = fields.Float()
    grams = fields.Float()


class MealFoodSchema(Schema):
    id = fields.Integer(dump_only=True)
    workspace_id = fields.Integer(dump_only=True)
    fdc_id = fields.Integer(dump_only=True)
    description = fields.String(dump_only=True)
    data_type = fields.String(dump_only=True, allow_none=True)
    category = fields.String(dump_only=True, allow_none=True)
    store_section = fields.String(validate=validate.OneOf(STORE_SECTIONS))
    source = fields.String(dump_only=True)
    publication_date = fields.String(dump_only=True, allow_none=True)
    fetched_at = fields.DateTime(dump_only=True, allow_none=True)
    nutrients = fields.List(fields.Nested(MealNutrientSchema), dump_only=True)
    portions = fields.List(fields.Nested(MealPortionSchema), dump_only=True)


class MealFoodPatchSchema(Schema):
    store_section = fields.String(validate=validate.OneOf(STORE_SECTIONS))


class MealFoodQuerySchema(Schema):
    q = fields.String(validate=validate.Length(max=100))
    limit = fields.Integer(load_default=100, validate=validate.Range(min=1, max=500))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))


class MealFdcImportResultSchema(Schema):
    created = fields.Integer()
    updated = fields.Integer()
    errors = fields.List(fields.String())
    fdc_ids = fields.List(fields.Integer())
    no_energy = fields.List(fields.Integer())


class MealFdcLookupSchema(Schema):
    fdc_id = fields.Integer(required=True, validate=validate.Range(min=1, max=2**31 - 1))


def _get_or_404(item_id) -> Food:
    return Food.get_scoped_or_404(item_id, f"Food {item_id} not found")


@blp.get("")
@blp.doc(security=BEARER)
@blp.arguments(MealFoodQuerySchema, location="query")
@blp.response(200, MealFoodSchema(many=True))
@requires_role("viewer")
@requires_scope("foods:read")
def list_foods(args):
    """Foods of the current workspace by description; `q` filters on the description."""
    stmt = Food.scoped().options(selectinload(Food.nutrients)).order_by(Food.description, Food.id)
    if args.get("q"):
        stmt = stmt.where(Food.description.ilike(f"%{args['q']}%"))
    return db.session.execute(stmt.limit(args["limit"]).offset(args["offset"])).scalars().all()


@blp.get("/<int:item_id>")
@blp.doc(security=BEARER)
@blp.response(200, MealFoodSchema)
@requires_role("viewer")
@requires_scope("foods:read")
def get_food(item_id):
    """One food with its stored FDC nutrients and its FDC portions."""
    return _get_or_404(item_id)


@blp.patch("/<int:item_id>")
@blp.doc(security=BEARER)
@blp.arguments(MealFoodPatchSchema)
@blp.response(200, MealFoodSchema)
@requires_role("member")
@requires_scope("foods:write")
def update_food(data, item_id):
    """Set the store section (nutrients and portions only change by re-importing from FDC)."""
    food = _get_or_404(item_id)
    if "store_section" in data:
        set_section(food, data["store_section"])
    db.session.commit()
    return food


@blp.delete("/<int:item_id>")
@blp.doc(security=BEARER)
@blp.response(204)
@requires_role("admin")
@requires_scope("foods:write")
def remove_food(item_id):
    """Delete a food no recipe uses (409 while a recipe ingredient uses it)."""
    food = _get_or_404(item_id)
    try:
        delete_food(food)
    except InUse as exc:
        abort(409, message=str(exc))
    db.session.commit()


@blp.post("/import")
@blp.doc(security=BEARER, requestBody={"content": {
    "application/json": {"schema": {"type": "object"}},
    "multipart/form-data": {"schema": {"type": "object", "properties": {
        "file": {"type": "string", "format": "binary"}}}}}})
@blp.response(200, MealFdcImportResultSchema)
@requires_role("member")
@requires_scope("foods:write")
def import_fdc():
    """Import FoodData Central JSON (one food, a list, a bulk download file or search results)
    as the body or a multipart `file`. 400 over 2 MiB or 200 foods, or when it is not FDC JSON."""
    f = request.files.get("file")
    raw = f.read(fdc.MAX_UPLOAD_BYTES + 1) if f is not None else request.get_data(cache=False)
    if not raw:
        abort(400, message="Send the FDC JSON as the body or as a multipart file")
    try:
        return fdc.load_fdc_json(fdc.decode_upload(raw), current_workspace_id())
    except (fdc.ImportLimitError, fdc.FdcFormatError) as exc:
        abort(400, message=str(exc))
    except UnicodeDecodeError:
        abort(400, message="FDC JSON must be UTF-8")


@blp.post("/lookup")
@blp.doc(security=BEARER)
@blp.arguments(MealFdcLookupSchema)
@blp.response(200, MealFdcImportResultSchema)
@requires_role("member")
@requires_scope("foods:write")
def lookup_fdc(data):
    """Fetch one food live from FoodData Central by FDC id. 409 while the live lookup is off
    (the default), 404 when FDC has no such food, 502 for other FDC failures."""
    try:
        return fdc_live.lookup_and_load(data["fdc_id"], current_workspace_id())
    except NotConfigured as exc:
        abort(409, message=str(exc))
    except NotFound as exc:
        abort(404, message=str(exc))
    except ConnectorError as exc:
        abort(502, message=fdc_live.connector().redact(str(exc)))
    except (fdc.ImportLimitError, fdc.FdcFormatError, EditError) as exc:
        abort(502, message=str(exc))
