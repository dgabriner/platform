"""user settings: timezone, hidden apps, session generation

Additive columns on users. No table rebuild: ADD COLUMN keeps child rows
(memberships, tokens, invites) pointed at the same user id.

Revision ID: 0036_user_settings
Revises: 0035_subject_alerts_signal
Create Date: 2026-10-09 07:40:00

"""
from alembic import op
import sqlalchemy as sa


revision = "0036_user_settings"
down_revision = "0035_subject_alerts_signal"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("timezone", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("hidden_apps", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("auth_rev", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    op.drop_column("users", "auth_rev")
    op.drop_column("users", "hidden_apps")
    op.drop_column("users", "timezone")
