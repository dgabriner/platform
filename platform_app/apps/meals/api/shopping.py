"""/api/v1/shopping (C8): the week's shopping list in grams (summed across recipes, pantry
subtracted), saving it, and checking items off. Token scopes shopping:read, shopping:write."""
from datetime import date

from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields

from platform_app.apps.meals import week_start
from platform_app.apps.meals.models.shopping_list import ShoppingItem
from platform_app.apps.meals.shopping import build_list, compute_shopping, is_stale, set_checked, stored_list
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint("meal_shopping_api", __name__, url_prefix="/api/v1/shopping",
                description="Meal Planner shopping list (read: viewer, write: member; "
                            "token scopes: shopping:read, shopping:write)")


class MealShopWeekSchema(Schema):
    week = fields.Date(metadata={"description": "any day of the week (default: this week)"})


class MealShopItemSchema(Schema):
    id = fields.Integer(dump_only=True)
    list_id = fields.Integer(dump_only=True)
    food_id = fields.Integer(dump_only=True, allow_none=True)
    name = fields.String(dump_only=True)
    store_section = fields.String(dump_only=True)
    needed_grams = fields.Float(dump_only=True)
    pantry_grams = fields.Float(dump_only=True)
    buy_grams = fields.Float(dump_only=True)
    checked = fields.Boolean(required=True)
    checked_at = fields.DateTime(dump_only=True, allow_none=True)


class MealShopCheckSchema(Schema):
    checked = fields.Boolean(required=True)


def _week(value: date | None) -> date:
    return week_start(value) if value else week_start()


def _round(item: dict) -> dict:
    return {**item, **{k: round(item[k], 2) for k in ("needed_grams", "pantry_grams", "buy_grams")}}


def list_payload(ws, start) -> dict:
    computed = compute_shopping(ws, start)
    sl = stored_list(ws, start)
    return {"week_start": start.isoformat(), "planned": computed["planned"],
            "computed": [_round(i) for i in computed["items"]], "text_items": computed["text_items"],
            "saved": None if sl is None else {
                "id": sl.id, "built_at": sl.built_at.isoformat(), "stale": is_stale(sl, computed),
                "items": MealShopItemSchema(many=True).dump(sl.items)}}


@blp.get("")
@blp.doc(security=BEARER)
@blp.arguments(MealShopWeekSchema, location="query")
@requires_role("viewer")
@requires_scope("shopping:read")
def get_list(args):
    """The computed list for the week and the saved list (with `stale` when the plan or pantry
    changed since it was built)."""
    return list_payload(current_workspace_id(), _week(args.get("week")))


@blp.post("/build")
@blp.doc(security=BEARER)
@blp.arguments(MealShopWeekSchema)
@requires_role("member")
@requires_scope("shopping:write")
def build(data):
    """Save or rebuild the week's list (checks stay on items whose amount did not grow)."""
    ws, start = current_workspace_id(), _week(data.get("week"))
    build_list(ws, start)
    db.session.commit()
    return list_payload(ws, start)


@blp.patch("/items/<int:item_id>")
@blp.doc(security=BEARER)
@blp.arguments(MealShopCheckSchema)
@blp.response(200, MealShopItemSchema)
@requires_role("member")
@requires_scope("shopping:write")
def check_item(data, item_id):
    """Check an item off (or back on)."""
    item = db.session.execute(ShoppingItem.scoped().where(ShoppingItem.id == item_id)).scalar()
    if item is None:
        abort(404, message=f"Shopping item {item_id} not found")
    set_checked(item, data["checked"])
    db.session.commit()
    return item
