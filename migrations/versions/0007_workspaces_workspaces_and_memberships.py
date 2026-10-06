"""workspaces and memberships

Stage 1 of replacing the global users.role (owner/staff/driver) with per-workspace roles:

1. create workspaces + memberships
2. create the default workspace and give every existing user a membership in it, mapping
   owner -> owner, staff -> member, driver -> viewer (anything else -> viewer, least privilege)
3. add greetings.workspace_id / products.workspace_id as NULLable, backfill them with the
   default workspace, then make them NOT NULL with an index and a foreign key

users.role is left untouched (the app no longer reads it), so this revision downgrades without
losing the legacy roles. A later revision drops users.role once nothing needs to roll back past
this point (stage 2).

Revision ID: 0007_workspaces
Revises: 0006_fix_greetings_seq
Create Date: 2026-10-05 18:35:42.356570

"""
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0007_workspaces'
down_revision = '0006_fix_greetings_seq'
branch_labels = None
depends_on = None

DEFAULT_SLUG = "default"
SCOPED_TABLES = ("greetings", "products")
ROLE_MAP = {"owner": "owner", "staff": "member", "driver": "viewer"}


def upgrade():
    # 1. schema for workspaces and memberships
    op.create_table('workspaces',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_workspaces')),
    sa.UniqueConstraint('slug', name=op.f('uq_workspaces_slug'))
    )
    op.create_table('memberships',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_memberships_user_id_users'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_memberships_workspace_id_workspaces'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_memberships')),
    sa.UniqueConstraint('user_id', 'workspace_id', name=op.f('uq_memberships_user_id'))
    )
    with op.batch_alter_table('memberships', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_memberships_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_memberships_workspace_id'), ['workspace_id'], unique=False)

    # 2. default workspace + one membership per existing user
    bind = op.get_bind()
    now = datetime.now(timezone.utc).replace(tzinfo=None)  # naive UTC, like utcnow()
    workspaces = sa.table('workspaces', sa.column('id', sa.Integer), sa.column('slug', sa.String),
                          sa.column('name', sa.String), sa.column('created_at', sa.DateTime))
    bind.execute(workspaces.insert().values(slug=DEFAULT_SLUG, name="Default workspace", created_at=now))
    ws_id = bind.execute(sa.select(workspaces.c.id).where(workspaces.c.slug == DEFAULT_SLUG)).scalar_one()

    users = sa.table('users', sa.column('id', sa.Integer), sa.column('role', sa.String))
    memberships = sa.table('memberships', sa.column('user_id', sa.Integer), sa.column('workspace_id', sa.Integer),
                           sa.column('role', sa.String), sa.column('created_at', sa.DateTime))
    mapped = sa.case(*[(users.c.role == old, new) for old, new in ROLE_MAP.items()], else_="viewer")
    bind.execute(memberships.insert().from_select(
        ['user_id', 'workspace_id', 'role', 'created_at'],
        sa.select(users.c.id, sa.literal(ws_id), mapped, sa.literal(now, sa.DateTime))))

    # 3. workspace_id on feature tables: add NULLable, backfill, then tighten
    for table in SCOPED_TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column('workspace_id', sa.Integer(), nullable=True))
        t = sa.table(table, sa.column('workspace_id', sa.Integer))
        bind.execute(t.update().where(t.c.workspace_id.is_(None)).values(workspace_id=ws_id))
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.alter_column('workspace_id', existing_type=sa.Integer(), nullable=False)
            batch_op.create_index(batch_op.f(f'ix_{table}_workspace_id'), ['workspace_id'], unique=False)
            batch_op.create_foreign_key(batch_op.f(f'fk_{table}_workspace_id_workspaces'), 'workspaces',
                                        ['workspace_id'], ['id'])


def downgrade():
    # Rows of every workspace end up in one shared table again, and memberships are lost.
    # users.role was never changed, so the legacy roles are intact.
    for table in reversed(SCOPED_TABLES):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_constraint(batch_op.f(f'fk_{table}_workspace_id_workspaces'), type_='foreignkey')
            batch_op.drop_index(batch_op.f(f'ix_{table}_workspace_id'))
            batch_op.drop_column('workspace_id')

    with op.batch_alter_table('memberships', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_memberships_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_memberships_user_id'))

    op.drop_table('memberships')
    op.drop_table('workspaces')
