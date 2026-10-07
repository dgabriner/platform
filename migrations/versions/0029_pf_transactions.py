"""portfolio transactions (C5): buys, sells, dividends and fees per holding

Revision ID: 0029_pf_transactions
Revises: 0028_wd_related_theses
Create Date: 2026-10-07 13:05:00.000000

Additive only: one new table, no change to existing tables.
"""
from alembic import op
import sqlalchemy as sa


revision = '0029_pf_transactions'
down_revision = '0028_wd_related_theses'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('pf_transactions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('holding_id', sa.Integer(), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('quantity', sa.Float(), nullable=True),
        sa.Column('price', sa.Float(), nullable=True),
        sa.Column('amount', sa.Float(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('workspace_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['holding_id'], ['pf_holdings.id'],
                                name=op.f('fk_pf_transactions_holding_id_pf_holdings'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'],
                                name=op.f('fk_pf_transactions_workspace_id_workspaces')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_pf_transactions'))
    )
    with op.batch_alter_table('pf_transactions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_pf_transactions_date'), ['date'], unique=False)
        batch_op.create_index(batch_op.f('ix_pf_transactions_holding_id'), ['holding_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_pf_transactions_workspace_id'), ['workspace_id'], unique=False)


def downgrade():
    with op.batch_alter_table('pf_transactions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_pf_transactions_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_pf_transactions_holding_id'))
        batch_op.drop_index(batch_op.f('ix_pf_transactions_date'))
    op.drop_table('pf_transactions')
