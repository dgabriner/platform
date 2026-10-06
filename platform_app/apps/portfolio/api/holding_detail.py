"""GET /api/v1/portfolio/holdings/<id>/detail: holding detail for the current workspace (P4.3)."""
from flask_smorest import Blueprint
from marshmallow import Schema, fields

from platform_app.apps.portfolio.api.holdings import HoldingSchema
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.extensions import db

blp = Blueprint(
    "portfolio_holding_detail_api", __name__,
    url_prefix="/api/v1/portfolio/holdings",
    description="Holding detail in the current workspace (viewer; token scope holdings:read).",
)


class DetailScenarioSchema(Schema):
    id = fields.Integer()
    name = fields.String()
    horizon_months = fields.Integer(allow_none=True)
    rate_change_pct = fields.Float(allow_none=True)
    inflation_pct = fields.Float(allow_none=True)


class DetailAllocationSchema(Schema):
    price = fields.Float(allow_none=True)
    price_source = fields.String(allow_none=True)
    price_note = fields.String(allow_none=True)
    value = fields.Float(allow_none=True)
    weight = fields.Float(allow_none=True)
    target_weight = fields.Float(allow_none=True)
    normalized_target = fields.Float(allow_none=True)
    suggestion = fields.Float(allow_none=True)


class HoldingDetailSchema(Schema):
    holding = fields.Nested(HoldingSchema)
    series_key = fields.Method("_series_key")
    allocation = fields.Nested(DetailAllocationSchema, attribute="row", allow_none=True)
    allocation_total = fields.Float()
    scenarios = fields.List(fields.Nested(DetailScenarioSchema))

    def _series_key(self, d):
        return d["series"].key if d.get("series") is not None else None


def _get_or_404(item_id) -> Holding:
    return Holding.get_scoped_or_404(item_id, f"Holding {item_id} not found")


@blp.get("")
@blp.doc(security=BEARER)
@blp.response(200, HoldingSchema(many=True))
@requires_role("viewer")
@requires_scope("holdings:read")
def list_portfolio_holdings():
    """List holdings (same rows as /api/v1/holdings). Exists so this blueprint prefix is a
    working collection URL; detail is /<id>/detail."""
    return db.session.execute(Holding.scoped().order_by(Holding.id.desc()).limit(50)).scalars().all()


@blp.get("/<int:item_id>/detail")
@blp.doc(security=BEARER)
@blp.response(200, HoldingDetailSchema)
@requires_role("viewer")
@requires_scope("holdings:read")
def get_holding_detail(item_id):
    """One holding with allocation share, cost-basis pricing note, linked series key, and
    this workspace's macro scenarios (portfolio-wide; no per-holding link in the schema)."""
    from platform_app.apps.portfolio.detail import holding_detail
    return holding_detail(_get_or_404(item_id))
