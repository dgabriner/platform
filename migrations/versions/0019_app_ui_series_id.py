"""app ui: optional series_id on commodities and holdings

Lets Commodities and Portfolio pages link a row to a core series (by id) and draw an
ECharts chart of its observations. Additive nullable columns only.

Revision ID: 0019_app_ui_series
Revises: 0018_data_core
Create Date: 2026-10-05 21:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '0019_app_ui_series'
down_revision = '0018_data_core'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('cmd_commodities', schema=None) as batch_op:
        batch_op.add_column(sa.Column('series_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_cmd_commodities_series_id'), ['series_id'], unique=False)
        batch_op.create_foreign_key(
            batch_op.f('fk_cmd_commodities_series_id_series'), 'series', ['series_id'], ['id'],
            ondelete='SET NULL')

    with op.batch_alter_table('pf_holdings', schema=None) as batch_op:
        batch_op.add_column(sa.Column('series_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_pf_holdings_series_id'), ['series_id'], unique=False)
        batch_op.create_foreign_key(
            batch_op.f('fk_pf_holdings_series_id_series'), 'series', ['series_id'], ['id'],
            ondelete='SET NULL')


def downgrade():
    with op.batch_alter_table('pf_holdings', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_pf_holdings_series_id_series'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_pf_holdings_series_id'))
        batch_op.drop_column('series_id')

    with op.batch_alter_table('cmd_commodities', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_cmd_commodities_series_id_series'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_cmd_commodities_series_id'))
        batch_op.drop_column('series_id')
