"""/api/v1/portfolio/transactions: buys, sells, dividends and fees in the current workspace (C5).

Read: viewer, token scope transactions:read. Create: member, transactions:write. Delete: admin,
transactions:write. The holding must belong to the current workspace (422 otherwise, no
existence leak). A sell that would take the holding below zero shares is 422; deleting a buy
that would do so is 409 (C5b). Rows are validated with the same check_transaction as the page and the CSV
import: buy and sell need quantity and price, dividend and fee need amount.
"""
from flask_smorest import Blueprint, abort
from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from platform_app.apps.portfolio.ledger import delete_error, sell_error
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.models.transaction import KINDS, Transaction, check_transaction
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint("portfolio_transactions_api", __name__, url_prefix="/api/v1/portfolio/transactions",
                description="Portfolio transactions in the current workspace (read: viewer, write: member, "
                            "delete: admin; token scopes: transactions:read, transactions:write)")


class TransactionSchema(Schema):
    id = fields.Integer(dump_only=True)
    workspace_id = fields.Integer(dump_only=True)
    holding_id = fields.Integer(required=True)
    symbol = fields.Method("_symbol", dump_only=True)
    date = fields.Date(required=True)
    kind = fields.String(required=True, validate=validate.OneOf(KINDS))
    quantity = fields.Float(allow_none=True)
    price = fields.Float(allow_none=True)
    amount = fields.Float(allow_none=True)
    notes = fields.String(allow_none=True, validate=validate.Length(max=5000))
    created_at = fields.DateTime(dump_only=True)

    def _symbol(self, obj):
        return obj.holding.symbol if obj.holding is not None else None

    @validates_schema
    def _check(self, data, **kwargs):
        try:
            check_transaction(data.get("kind"), data.get("quantity"), data.get("price"), data.get("amount"))
        except ValueError as exc:
            raise ValidationError(str(exc)) from None


class TransactionQuerySchema(Schema):
    holding_id = fields.Integer(load_default=None)
    limit = fields.Integer(load_default=100, validate=validate.Range(min=1, max=500))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))


@blp.get("")
@blp.doc(security=BEARER)
@blp.arguments(TransactionQuerySchema, location="query")
@blp.response(200, TransactionSchema(many=True))
@requires_role("viewer")
@requires_scope("transactions:read")
def list_transactions(args):
    """Transactions of the current workspace, newest date first (optionally one holding)."""
    stmt = Transaction.scoped()
    if args["holding_id"] is not None:
        stmt = stmt.where(Transaction.holding_id == args["holding_id"])
    stmt = stmt.order_by(Transaction.date.desc(), Transaction.id.desc())
    return db.session.execute(stmt.limit(args["limit"]).offset(args["offset"])).scalars().all()


@blp.post("")
@blp.doc(security=BEARER)
@blp.arguments(TransactionSchema)
@blp.response(201, TransactionSchema)
@requires_role("member")
@requires_scope("transactions:write")
def create_transaction(data):
    """Add a transaction to a holding of the current workspace (member and above)."""
    hid = data["holding_id"]
    holding = db.session.execute(Holding.scoped().where(Holding.id == hid)).scalar()
    if holding is None:
        abort(422, errors={"json": {"holding_id": [f"Holding {hid} not found in this workspace"]}})
    kind, qty, price, amount = check_transaction(data["kind"], data.get("quantity"), data.get("price"),
                                                 data.get("amount"))
    problem = sell_error(holding, data["date"], kind, qty)
    if problem:
        abort(422, errors={"json": {"quantity": [problem]}})
    obj = Transaction(workspace_id=current_workspace_id(), holding_id=hid, date=data["date"], kind=kind,
                      quantity=qty, price=price, amount=amount, notes=data.get("notes"))
    db.session.add(obj)
    db.session.commit()
    return obj


@blp.get("/<int:item_id>")
@blp.doc(security=BEARER)
@blp.response(200, TransactionSchema)
@requires_role("viewer")
@requires_scope("transactions:read")
def get_transaction(item_id):
    """One transaction."""
    return Transaction.get_scoped_or_404(item_id, f"Transaction {item_id} not found")


@blp.delete("/<int:item_id>")
@blp.doc(security=BEARER)
@blp.response(204)
@blp.alt_response(409, description="Deleting this buy would take the holding below zero shares")
@requires_role("admin")
@requires_scope("transactions:write")
def delete_transaction(item_id):
    """Delete a transaction (admin and above). 409 when it is a buy whose removal would take the
    holding below zero shares on some date (delete the later sells first)."""
    obj = Transaction.get_scoped_or_404(item_id, f"Transaction {item_id} not found")
    problem = delete_error(obj)
    if problem:
        abort(409, message=problem)
    db.session.delete(obj)
    db.session.commit()
