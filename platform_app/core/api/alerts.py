"""/api/v1/alert-rules and /api/v1/alert-events: workspace alert rules on (global) series.

Read: viewer + alerts:read. Create and update: member + alerts:write. Delete: admin +
alerts:write. Rules managed by an app (Commodities Tracker thresholds) accept only `enabled`
here (409 otherwise); change them through the app. Other workspaces' rows are 404.
"""
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate

from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import current_user_id, requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.models.alert import ALERT_KINDS
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint("alerts_api", __name__, url_prefix="/api/v1",
                description="Alert rules and events in the current workspace (read: viewer, write: member, "
                            "delete: admin; token scopes: alerts:read, alerts:write)")


class AlertRuleSchema(Schema):
    id = fields.Integer(dump_only=True)
    workspace_id = fields.Integer(dump_only=True)
    name = fields.String(load_default="", validate=validate.Length(max=200))
    series_id = fields.Integer(required=True)
    series_key = fields.String(dump_only=True, attribute="series.key")
    kind = fields.String(required=True, validate=validate.OneOf(ALERT_KINDS), metadata={
        "description": "above: value >= threshold; below: value <= threshold; pct_up / pct_down: change "
                       "over window_days of at least threshold percent"})
    threshold = fields.Float(required=True, allow_nan=False)
    window_days = fields.Integer(allow_none=True, metadata={"description": "Required for pct_up and pct_down"})
    enabled = fields.Boolean(load_default=True)
    armed = fields.Boolean(dump_only=True, metadata={"description": "False while firing; re-arms when the "
                                                                    "condition clears"})
    condition = fields.String(dump_only=True, attribute="condition_text")
    managed_by = fields.String(dump_only=True, allow_none=True)
    last_evaluated_at = fields.DateTime(dump_only=True, allow_none=True)
    last_fired_at = fields.DateTime(dump_only=True, allow_none=True)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True, allow_none=True)


class AlertRulePatchSchema(AlertRuleSchema):
    """Used with partial=True for updates."""


class AlertRuleQuerySchema(Schema):
    series_id = fields.Integer()
    enabled = fields.Boolean()
    limit = fields.Integer(load_default=100, validate=validate.Range(min=1, max=500))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))


class AlertEventSchema(Schema):
    id = fields.Integer()
    rule_id = fields.Integer()
    series_id = fields.Integer()
    observation_date = fields.Date()
    value = fields.Float()
    base_date = fields.Date(allow_none=True)
    base_value = fields.Float(allow_none=True)
    change_pct = fields.Float(allow_none=True)
    message = fields.String()
    created_at = fields.DateTime()


class AlertEventQuerySchema(Schema):
    rule_id = fields.Integer()
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=500))


def _get_or_404(rule_id):
    from platform_app.core.models import AlertRule
    return AlertRule.get_scoped_or_404(rule_id, f"Alert rule {rule_id} not found")


def _validated(data, rule=None):
    """Merge `data` over `rule` and validate the result (422 on errors)."""
    from platform_app.core.alerts.rules import validate_rule
    from platform_app.core.models import Series
    merged = {k: getattr(rule, k) for k in ("series_id", "kind", "threshold", "window_days")} if rule else {}
    merged.update({k: v for k, v in data.items() if k in ("series_id", "kind", "threshold", "window_days")})
    if db.session.get(Series, merged.get("series_id")) is None:
        abort(422, errors={"json": {"series_id": [f"Series {merged.get('series_id')} not found"]}})
    try:
        kind, threshold, window_days = validate_rule(merged.get("kind"), merged.get("threshold"),
                                                     merged.get("window_days"))
    except ValueError as exc:
        abort(422, errors={"json": {"rule": [str(exc)]}})
    return dict(data, kind=kind, threshold=threshold, window_days=window_days, series_id=merged["series_id"])


@blp.get("/alert-rules")
@blp.doc(security=BEARER)
@blp.arguments(AlertRuleQuerySchema, location="query")
@blp.response(200, AlertRuleSchema(many=True))
@requires_role("viewer")
@requires_scope("alerts:read")
def list_rules(args):
    """Alert rules of the current workspace."""
    from platform_app.core.models import AlertRule
    stmt = AlertRule.scoped().order_by(AlertRule.id)
    if args.get("series_id"):
        stmt = stmt.where(AlertRule.series_id == args["series_id"])
    if "enabled" in args:
        stmt = stmt.where(AlertRule.enabled.is_(args["enabled"]))
    return db.session.execute(stmt.limit(args["limit"]).offset(args["offset"])).scalars().all()


@blp.post("/alert-rules")
@blp.doc(security=BEARER)
@blp.arguments(AlertRuleSchema)
@blp.response(201, AlertRuleSchema)
@requires_role("member")
@requires_scope("alerts:write")
def create_rule(data):
    """Create an alert rule on any series (member and above)."""
    from platform_app.core.models import AlertRule
    rule = AlertRule(workspace_id=current_workspace_id(), created_by_id=current_user_id(), **_validated(data))
    db.session.add(rule)
    db.session.commit()
    return rule


@blp.get("/alert-rules/<int:rule_id>")
@blp.doc(security=BEARER)
@blp.response(200, AlertRuleSchema)
@requires_role("viewer")
@requires_scope("alerts:read")
def get_rule(rule_id):
    """One alert rule."""
    return _get_or_404(rule_id)


@blp.route("/alert-rules/<int:rule_id>", methods=["PUT", "PATCH"])
@blp.doc(security=BEARER)
@blp.arguments(AlertRulePatchSchema(partial=True))
@blp.response(200, AlertRuleSchema)
@requires_role("member")
@requires_scope("alerts:write")
def update_rule(data, rule_id):
    """Change an alert rule (member and above). Managed rules accept only `enabled`."""
    rule = _get_or_404(rule_id)
    if rule.is_managed and set(data) - {"enabled"}:
        abort(409, message=f"This rule is managed by {rule.managed_by}; only 'enabled' can change here")
    if set(data) - {"enabled", "name"}:
        data = _validated(data, rule)
        if (data["series_id"], data["kind"], data["threshold"], data["window_days"]) != (
                rule.series_id, rule.kind, rule.threshold, rule.window_days):
            rule.armed = True
    for k, v in data.items():
        setattr(rule, k, v)
    db.session.commit()
    return rule


@blp.delete("/alert-rules/<int:rule_id>")
@blp.doc(security=BEARER)
@blp.response(204)
@requires_role("admin")
@requires_scope("alerts:write")
def delete_rule(rule_id):
    """Delete an alert rule with its events and notifications (admin and above)."""
    rule = _get_or_404(rule_id)
    if rule.is_managed:
        abort(409, message=f"This rule is managed by {rule.managed_by}; remove it there")
    db.session.delete(rule)
    db.session.commit()


@blp.get("/alert-events")
@blp.doc(security=BEARER)
@blp.arguments(AlertEventQuerySchema, location="query")
@blp.response(200, AlertEventSchema(many=True))
@requires_role("viewer")
@requires_scope("alerts:read")
def list_events(args):
    """Recorded alert events of the current workspace, newest first."""
    from platform_app.core.models import AlertEvent
    stmt = AlertEvent.scoped().order_by(AlertEvent.id.desc()).limit(args["limit"])
    if args.get("rule_id"):
        stmt = stmt.where(AlertEvent.rule_id == args["rule_id"])
    return db.session.execute(stmt).scalars().all()
