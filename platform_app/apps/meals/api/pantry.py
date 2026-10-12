"""/api/v1/pantry: what is already at home, in grams (C8). The shopping list subtracts it.
Token scopes pantry:read, pantry:write."""
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate
from sqlalchemy.orm import selectinload

from platform_app.apps.meals.edits import EditError, upsert_pantry
from platform_app.apps.meals.models.pantry_item import PantryItem
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.extensions import db

blp = Blueprint("meal_pantry_api", __name__, url_prefix="/api/v1/pantry",
                description="Meal Planner pantry in grams (read: viewer, write and delete: member; "
                            "token scopes: pantry:read, pantry:write)")


class MealPantrySchema(Schema):
    id = fields.Integer(dump_only=True)
    workspace_id = fields.Integer(dump_only=True)
    food_id = fields.Integer(required=True)
    food = fields.Function(lambda p: p.food.description if p.food else None, dump_only=True)
    grams = fields.Float(validate=validate.Range(min=0))
    quantity = fields.Float(load_only=True, validate=validate.Range(min=0, min_inclusive=False))
    unit = fields.String(load_only=True, validate=validate.Length(max=20))
    note = fields.String(allow_none=True, validate=validate.Length(max=200))
    updated_at = fields.DateTime(dump_only=True, allow_none=True)


@blp.get("")
@blp.doc(security=BEARER)
@blp.response(200, MealPantrySchema(many=True))
@requires_role("viewer")
@requires_scope("pantry:read")
def list_pantry():
    """Pantry rows of the current workspace."""
    return db.session.execute(PantryItem.scoped().options(selectinload(PantryItem.food))
                              .order_by(PantryItem.id)).scalars().all()


@blp.post("")
@blp.doc(security=BEARER)
@blp.arguments(MealPantrySchema)
@blp.response(200, MealPantrySchema)
@requires_role("member")
@requires_scope("pantry:write")
def set_pantry(data):
    """Set the amount at home for a food (grams, or quantity and unit); replaces the stored one."""
    try:
        row, _created = upsert_pantry(data["food_id"], grams=data.get("grams"), quantity=data.get("quantity"),
                                      unit=data.get("unit"), note=data.get("note"))
    except EditError as exc:
        abort(422, message=str(exc))
    db.session.commit()
    return row


@blp.delete("/<int:item_id>")
@blp.doc(security=BEARER)
@blp.response(204)
@requires_role("member")
@requires_scope("pantry:write")
def delete_pantry(item_id):
    """Delete a pantry row (member and above, same as the page)."""
    row = PantryItem.get_scoped_or_404(item_id, f"Pantry item {item_id} not found")
    db.session.delete(row)
    db.session.commit()
