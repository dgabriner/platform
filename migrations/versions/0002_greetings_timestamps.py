"""greetings.created_at -> DATETIME, add updated_at; tighten PK nullability.

Legacy rows are preserved: values are copied into a new DATETIME column (no lossy CAST),
then the table is rebuilt with batch mode (needed on SQLite).

Revision ID: 0002_greetings_timestamps
Revises: 0001_baseline
Create Date: 2026-10-05
"""
import sqlalchemy as sa
from alembic import op

revision = "0002_greetings_timestamps"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    with op.batch_alter_table("greetings") as batch:
        batch.add_column(sa.Column("created_at_new", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("updated_at", sa.DateTime(), nullable=True))
    if bind.dialect.name == "postgresql":
        bind.execute(sa.text("UPDATE greetings SET created_at_new = created_at::timestamp"))
    else:
        bind.execute(sa.text("UPDATE greetings SET created_at_new = created_at"))
    with op.batch_alter_table("greetings", recreate="always") as batch:
        batch.drop_column("created_at")
        batch.alter_column("created_at_new", new_column_name="created_at",
                           existing_type=sa.DateTime(), nullable=False)
        batch.alter_column("id", existing_type=sa.Integer(), nullable=False)
    with op.batch_alter_table("counters", recreate="always") as batch:
        batch.alter_column("key", existing_type=sa.Text(), nullable=False)
        batch.alter_column("value", existing_type=sa.Integer(), server_default=None, existing_nullable=False)


def downgrade():
    with op.batch_alter_table("greetings", recreate="always") as batch:
        batch.drop_column("updated_at")
