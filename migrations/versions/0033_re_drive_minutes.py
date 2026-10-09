"""realestate: drive time in minutes on watched listings

Revision ID: 0033_re_drive_minutes
Revises: 0032_pb_areas_priority
Create Date: 2026-10-09

Additive only. `drive_minutes` is nullable, so existing rows stay valid.
"""
from alembic import op
import sqlalchemy as sa


revision = "0033_re_drive_minutes"
down_revision = "0032_pb_areas_priority"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("re_properties", schema=None) as batch_op:
        batch_op.add_column(sa.Column("drive_minutes", sa.Integer(), nullable=True))


def downgrade():
    with op.batch_alter_table("re_properties", schema=None) as batch_op:
        batch_op.drop_column("drive_minutes")
