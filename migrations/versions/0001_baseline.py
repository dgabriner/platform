"""Baseline: greetings + counters (matches the original pre-Alembic hello.db schema).

Idempotent: on a legacy hello.db the tables already exist, so they are left untouched
and their data is preserved.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-10-05
"""
import sqlalchemy as sa
from alembic import op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "greetings" not in existing:
        op.create_table(
            "greetings",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("name", sa.Text(), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("created_at", sa.Text(), nullable=False),
        )
    if "counters" not in existing:
        op.create_table(
            "counters",
            sa.Column("key", sa.Text(), primary_key=True),
            sa.Column("value", sa.Integer(), nullable=False, server_default="0"),
        )
    # Seed the classic first greeting + visit counter on brand-new databases.
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT COUNT(*) FROM greetings")).scalar() == 0:
        bind.execute(sa.text(
            "INSERT INTO greetings (name, message, created_at) "
            "VALUES ('World', 'Hello, world!', CURRENT_TIMESTAMP)"))
    if bind.execute(sa.text("SELECT COUNT(*) FROM counters WHERE key='visits'")).scalar() == 0:
        bind.execute(sa.text("INSERT INTO counters (key, value) VALUES ('visits', 0)"))


def downgrade():
    op.drop_table("counters")
    op.drop_table("greetings")
