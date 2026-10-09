"""projects: area on projects, priority on tasks

Revision ID: 0032_pb_areas_priority
Revises: 0031_meal_c8_foods_plan_shop
Create Date: 2026-10-09

Additive only. `area` is nullable. `priority` defaults to 'normal' for existing tasks.
C8 meals is migration 0031 on the box. This file is numbered 0032 and revises that
change (retargeted from 0030 when the lane was stacked on c8-meals).
"""
from alembic import op
import sqlalchemy as sa


revision = "0032_pb_areas_priority"
down_revision = "0031_meal_c8_foods_plan_shop"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("pb_projects", schema=None) as batch_op:
        batch_op.add_column(sa.Column("area", sa.String(length=80), nullable=True))
    with op.batch_alter_table("pb_tasks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("priority", sa.String(length=20), server_default="normal", nullable=False))


def downgrade():
    with op.batch_alter_table("pb_tasks", schema=None) as batch_op:
        batch_op.drop_column("priority")
    with op.batch_alter_table("pb_projects", schema=None) as batch_op:
        batch_op.drop_column("area")
