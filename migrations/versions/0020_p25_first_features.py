"""p2.5 first features: alerts, targets, deal terms, ingredients, progress

Adds the columns each app needs for its first useful feature:
- commodities: alert_above / alert_below thresholds
- portfolio: target_weight (percent of portfolio)
- realestate: down_payment_pct, loan_rate_pct, loan_term_years
- meals: ingredients text on recipes
- projects: budget_spent on projects, hours_spent on tasks

Revision ID: 0020_p25_first_feat
Revises: 0019_app_ui_series
Create Date: 2026-10-05 21:55:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '0020_p25_first_feat'
down_revision = '0019_app_ui_series'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('cmd_commodities', schema=None) as batch_op:
        batch_op.add_column(sa.Column('alert_above', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('alert_below', sa.Float(), nullable=True))

    with op.batch_alter_table('pf_holdings', schema=None) as batch_op:
        batch_op.add_column(sa.Column('target_weight', sa.Float(), nullable=True))

    with op.batch_alter_table('re_properties', schema=None) as batch_op:
        batch_op.add_column(sa.Column('down_payment_pct', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('loan_rate_pct', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('loan_term_years', sa.Integer(), nullable=True))

    with op.batch_alter_table('meal_recipes', schema=None) as batch_op:
        batch_op.add_column(sa.Column('ingredients', sa.Text(), nullable=True))

    with op.batch_alter_table('pb_projects', schema=None) as batch_op:
        batch_op.add_column(sa.Column('budget_spent', sa.Float(), nullable=True))

    with op.batch_alter_table('pb_tasks', schema=None) as batch_op:
        batch_op.add_column(sa.Column('hours_spent', sa.Float(), nullable=True))


def downgrade():
    with op.batch_alter_table('pb_tasks', schema=None) as batch_op:
        batch_op.drop_column('hours_spent')

    with op.batch_alter_table('pb_projects', schema=None) as batch_op:
        batch_op.drop_column('budget_spent')

    with op.batch_alter_table('meal_recipes', schema=None) as batch_op:
        batch_op.drop_column('ingredients')

    with op.batch_alter_table('re_properties', schema=None) as batch_op:
        batch_op.drop_column('loan_term_years')
        batch_op.drop_column('loan_rate_pct')
        batch_op.drop_column('down_payment_pct')

    with op.batch_alter_table('pf_holdings', schema=None) as batch_op:
        batch_op.drop_column('target_weight')

    with op.batch_alter_table('cmd_commodities', schema=None) as batch_op:
        batch_op.drop_column('alert_below')
        batch_op.drop_column('alert_above')
