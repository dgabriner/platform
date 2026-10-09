"""projects: area on projects, priority on tasks

Revision ID: 0032_pb_areas_priority
Revises: 0030_re_watch_changes
Create Date: 2026-10-09

Additive only. `area` is nullable. `priority` defaults to 'normal' for existing tasks.
C8 meals is migration 0031 on the box. This file is numbered 0032 so it follows that
change. down_revision stays on 0030 until 0031 is in this tree; retarget it onto the
0031 revision id when that migration lands, before applying the patch on the box.
"""
from alembic import op
import sqlalchemy as sa


revision = "0032_pb_areas_priority"
down_revision = "0030_re_watch_changes"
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
