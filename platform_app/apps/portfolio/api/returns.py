"""GET /api/v1/portfolio/returns: per-holding and portfolio returns for the current workspace (C5).

Viewer and above; token scope transactions:read (returns are derived from transactions).
Returns are fractions (0.1234 = 12.34 percent); formulas in apps/portfolio/README.md.
"""
from flask_smorest import Blueprint
from marshmallow import Schema, fields

from platform_app.apps.portfolio.returns import workspace_returns
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint("portfolio_returns_api", __name__, url_prefix="/api/v1/portfolio/returns",
                description="Portfolio returns from transactions and stored prices (viewer; token scope "
                            "transactions:read)")


class ReturnsQuerySchema(Schema):
    as_of = fields.Date(load_default=None)


class _Metrics(Schema):
    market_value = fields.Float()
    bought = fields.Float()
    proceeds = fields.Float()
    dividends = fields.Float()
    fees = fields.Float()
    gain = fields.Float()
    simple = fields.Float(allow_none=True)
    twr = fields.Float(allow_none=True)
    mwr = fields.Float(allow_none=True)
    start = fields.Date(allow_none=True)
    count = fields.Integer()


class ReturnRowSchema(_Metrics):
    holding_id = fields.Function(lambda r: r["holding"].id)
    symbol = fields.Function(lambda r: r["holding"].symbol)
    holding_quantity = fields.Function(lambda r: r["holding"].quantity)
    net_shares = fields.Float()
    quantity_mismatch = fields.Boolean()
    negative_shares = fields.Boolean()
    price = fields.Float(allow_none=True)
    price_source = fields.String(allow_none=True)


class ReturnsSchema(Schema):
    as_of = fields.Date()
    rows = fields.List(fields.Nested(ReturnRowSchema))
    total = fields.Nested(_Metrics, allow_none=True)
    without_transactions = fields.Integer()
    non_series_count = fields.Integer()
    negative_count = fields.Integer()


@blp.get("")
@blp.doc(security=BEARER)
@blp.arguments(ReturnsQuerySchema, location="query")
@blp.response(200, ReturnsSchema)
@requires_role("viewer")
@requires_scope("transactions:read")
def get_returns(args):
    """Simple, time-weighted and Modified Dietz returns per holding and for the portfolio."""
    return workspace_returns(current_workspace_id(), as_of=args["as_of"])
