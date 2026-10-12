"""portfolio and commodities pro columns: asset class, thesis label, shocks, recipe weights

Revision ID: 0034_pf_cmd_pro
Revises: 0033_re_drive_minutes
Create Date: 2026-10-09 07:22:22.000000

Additive only. New nullable columns on pf_holdings use ALTER TABLE ADD COLUMN (not a batch
rebuild) so pf_transactions rows that point at holdings are left in place. Two new tables.
"""
from alembic import op
import sqlalchemy as sa


revision = '0034_pf_cmd_pro'
down_revision = '0033_re_drive_minutes'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('pf_holdings', sa.Column('asset_class', sa.String(length=80), nullable=True))
    op.add_column('pf_holdings', sa.Column('thesis_label', sa.String(length=80), nullable=True))

    op.create_table('pf_scenario_shocks',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('scenario_id', sa.Integer(), nullable=False),
        sa.Column('factor', sa.String(length=80), nullable=False),
        sa.Column('change_pct', sa.Float(), nullable=False),
        sa.Column('thesis_label', sa.String(length=200), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('workspace_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['scenario_id'], ['pf_scenarios.id'],
                                name=op.f('fk_pf_scenario_shocks_scenario_id_pf_scenarios'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'],
                                name=op.f('fk_pf_scenario_shocks_workspace_id_workspaces')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_pf_scenario_shocks'))
    )
    op.create_index(op.f('ix_pf_scenario_shocks_scenario_id'), 'pf_scenario_shocks', ['scenario_id'], unique=False)
    op.create_index(op.f('ix_pf_scenario_shocks_workspace_id'), 'pf_scenario_shocks', ['workspace_id'], unique=False)

    op.create_table('cmd_recipe_lines',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('recipe_name', sa.String(length=80), nullable=False),
        sa.Column('ingredient_name', sa.String(length=80), nullable=False),
        sa.Column('commodity_id', sa.Integer(), nullable=True),
        sa.Column('weight', sa.Float(), nullable=False),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('workspace_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['commodity_id'], ['cmd_commodities.id'],
                                name=op.f('fk_cmd_recipe_lines_commodity_id_cmd_commodities'),
                                ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'],
                                name=op.f('fk_cmd_recipe_lines_workspace_id_workspaces')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_cmd_recipe_lines'))
    )
    op.create_index(op.f('ix_cmd_recipe_lines_commodity_id'), 'cmd_recipe_lines', ['commodity_id'], unique=False)
    op.create_index(op.f('ix_cmd_recipe_lines_workspace_id'), 'cmd_recipe_lines', ['workspace_id'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_cmd_recipe_lines_workspace_id'), table_name='cmd_recipe_lines')
    op.drop_index(op.f('ix_cmd_recipe_lines_commodity_id'), table_name='cmd_recipe_lines')
    op.drop_table('cmd_recipe_lines')
    op.drop_index(op.f('ix_pf_scenario_shocks_workspace_id'), table_name='pf_scenario_shocks')
    op.drop_index(op.f('ix_pf_scenario_shocks_scenario_id'), table_name='pf_scenario_shocks')
    op.drop_table('pf_scenario_shocks')
    op.drop_column('pf_holdings', 'thesis_label')
    op.drop_column('pf_holdings', 'asset_class')
