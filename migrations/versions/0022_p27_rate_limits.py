"""connector rate limits (P2.7 job scale): shared short-window rate limit per connector

One additive table, `connector_rate_limits` (platform_app/core/models/connector_state.py),
used by DbRateLimiter so every worker process spends one short-window budget per connector
(`Connector.rate_limit`, per second, minute or hour). The daily request count stays in
`connector_budgets` (0021_p27_followups); this table does not count requests. No existing
table is touched; downgrade drops it (the window simply starts empty again).

Stacking note: was 0019, then 0021, on older mains. Renumbered to 0022 when P2.7 job scale
was rebuilt on main 5023a6a, after 0021_p27_followups. One Alembic head only.

Revision ID: 0022_p27_rate_limits
Revises: 0021_p27_followups
Create Date: 2026-10-05 22:39:04.771696

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0022_p27_rate_limits'
down_revision = '0021_p27_followups'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'connector_rate_limits',
        sa.Column('connector', sa.String(length=40), nullable=False),
        sa.Column('calls', sa.JSON(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('connector', name=op.f('pk_connector_rate_limits')),
    )


def downgrade():
    op.drop_table('connector_rate_limits')
