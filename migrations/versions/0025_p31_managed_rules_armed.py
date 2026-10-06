"""p3.1 managed alert rules start disarmed when their threshold is already crossed

Data only, no schema change. 0024 backfilled every Commodities Tracker threshold as a managed
core rule with armed = true, so a threshold that the latest value already crossed would fire
a burst of alerts on the first evaluation. 0024 is merged and stays as it is; this migration
recomputes `armed` for managed rules that have no alert_events yet: false when the condition
holds on the series' latest observation (above: value >= threshold, below: value <= threshold),
true otherwise or when the series has no observations. Rules that already have events keep
their state. New managed rules get the same treatment from
platform_app.core.alerts.managed.initial_armed().

The rule logic is copied here on purpose so this migration never changes with app code.

Downgrade sets armed back to true for managed rules without events (the state 0024 left).

Revision ID: 0025_p31_managed_rules_armed
Revises: 0024_p30_watchlists_alerts
Create Date: 2026-10-06 02:25:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0025_p31_managed_rules_armed'
down_revision = '0024_p30_watchlists_alerts'
branch_labels = None
depends_on = None

rules = sa.table("alert_rules", sa.column("id", sa.Integer), sa.column("series_id", sa.Integer),
                 sa.column("kind", sa.String), sa.column("threshold", sa.Float), sa.column("armed", sa.Boolean),
                 sa.column("managed_by", sa.String))
events = sa.table("alert_events", sa.column("rule_id", sa.Integer))
obs = sa.table("observations", sa.column("series_id", sa.Integer), sa.column("date", sa.Date),
               sa.column("value", sa.Float))


def _managed_without_events():
    has_event = sa.exists().where(events.c.rule_id == rules.c.id)
    return sa.and_(rules.c.managed_by.isnot(None), ~has_event)


def _met(kind, threshold, value):
    if kind == "above":
        return value >= threshold
    if kind == "below":
        return value <= threshold
    return None   # managed rules are above / below only; anything else is left alone


def upgrade():
    bind = op.get_bind()
    rows = bind.execute(sa.select(rules.c.id, rules.c.series_id, rules.c.kind, rules.c.threshold)
                        .where(_managed_without_events()).order_by(rules.c.id)).all()
    for r in rows:
        latest = bind.execute(sa.select(obs.c.value).where(obs.c.series_id == r.series_id)
                              .order_by(obs.c.date.desc()).limit(1)).scalar()
        met = _met(r.kind, float(r.threshold), float(latest)) if latest is not None else False
        if met is None:
            continue
        bind.execute(rules.update().where(rules.c.id == r.id).values(armed=not met))


def downgrade():
    op.get_bind().execute(rules.update().where(_managed_without_events()).values(armed=True))
