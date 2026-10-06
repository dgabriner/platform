"""p2.7 follow-ups: connector daily budgets and observations.fetched_at

Additive only (tier 2):
- connector_budgets: one row per (connector, UTC day) counting HTTP requests, so every
  process shares one daily budget and it survives restarts.
- observations.fetched_at: nullable UTC timestamp of the fetch that last confirmed the value.
  Existing rows stay NULL (no backfill: we do not know when they were fetched).

observations is a child of series and nothing points at it. The SQLite downgrade rebuilds it
in batch mode; tests/test_migration_0021.py checks a seeded database keeps every observation,
series link and ingest run across 0021 down and up.

Revision ID: 0021_p27_followups
Revises: 0020_p25_first_feat
Create Date: 2026-10-05 22:59:14.232469

"""
from alembic import op
import sqlalchemy as sa


revision = '0021_p27_followups'
down_revision = '0020_p25_first_feat'
branch_labels = None
depends_on = None


def _lock_timeout():
    """Fail fast instead of queueing behind long transactions when altering observations."""
    if op.get_context().dialect.name == 'postgresql':
        op.execute("SET LOCAL lock_timeout = '5s'")


def upgrade():
    op.create_table(
        'connector_budgets',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('connector', sa.String(length=40), nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('requests', sa.Integer(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_connector_budgets')),
        sa.UniqueConstraint('connector', 'day', name=op.f('uq_connector_budgets_connector')),
    )
    _lock_timeout()
    # Nullable, no default: a metadata-only change on Postgres (no table rewrite).
    with op.batch_alter_table('observations', schema=None) as batch_op:
        batch_op.add_column(sa.Column('fetched_at', sa.DateTime(), nullable=True))


def downgrade():
    _lock_timeout()
    with op.batch_alter_table('observations', schema=None) as batch_op:
        batch_op.drop_column('fetched_at')
    op.drop_table('connector_budgets')
