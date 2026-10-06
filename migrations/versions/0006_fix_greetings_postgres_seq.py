"""Fix greetings id sequence left behind by batch recreate on Postgres.

Migration 0002 rebuilds greetings with recreate="always". On Postgres that can
leave the serial sequence named `_alembic_tmp_greetings_id_seq` with is_called
false, so the next INSERT reuses id 1 and hits a duplicate key. Rename the
sequence, re-own it, and setval to MAX(id).

Revision ID: 0006_fix_greetings_seq
Revises: 0005_products
Create Date: 2026-10-05
"""
import sqlalchemy as sa
from alembic import op

revision = "0006_fix_greetings_seq"
down_revision = "0005_products"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    # Idempotent: safe on DBs that never hit the bug and on ones already fixed.
    bind.execute(sa.text("""
    DO $fix$
    DECLARE
      seq regclass;
      max_id bigint;
    BEGIN
      IF to_regclass('public._alembic_tmp_greetings_id_seq') IS NOT NULL THEN
        ALTER SEQUENCE public._alembic_tmp_greetings_id_seq
          RENAME TO greetings_id_seq;
      END IF;

      seq := to_regclass('public.greetings_id_seq');
      IF seq IS NULL THEN
        RETURN;
      END IF;

      ALTER TABLE public.greetings
        ALTER COLUMN id SET DEFAULT nextval('public.greetings_id_seq');
      ALTER SEQUENCE public.greetings_id_seq OWNED BY public.greetings.id;

      SELECT COALESCE(MAX(id), 0) INTO max_id FROM public.greetings;
      IF max_id < 1 THEN
        PERFORM setval('public.greetings_id_seq', 1, false);
      ELSE
        PERFORM setval('public.greetings_id_seq', max_id, true);
      END IF;
    END
    $fix$;
    """))


def downgrade():
    # No safe reverse: renaming back would reintroduce the bug.
    pass
