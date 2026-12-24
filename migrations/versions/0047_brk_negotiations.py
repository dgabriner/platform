"""brokerage: structured negotiations (brk_proposals) and firm or indicative interest

Revision ID: 0047_brk_negotiations
Revises: 0040_cmd_procurement
Create Date: 2026-12-24 10:00:00.000000

Additive only (docs/specs/cp1-counterparty-identity.md, slice cp3; Danny approved 0047 on
2026-12-24). One new workspace-scoped table, brk_proposals, for the commercial terms each side
puts forward in a deal room; two new columns on brk_listings (firmness with a server default,
firm_until nullable); one nullable column on brk_messages (proposal_id). Nothing is dropped or
renamed, so the previous release keeps working on an upgraded database.

down_revision is the main head it lands on (commodities 0040, which revises 0039); later lanes re-point at 0047.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0047_brk_negotiations'
down_revision = '0040_cmd_procurement'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('brk_proposals',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('room_id', sa.Integer(), nullable=False),
    sa.Column('author_id', sa.Integer(), nullable=False),
    sa.Column('seq', sa.Integer(), nullable=False),
    sa.Column('side', sa.String(length=10), nullable=False),
    sa.Column('quantity', sa.Float(), nullable=False),
    sa.Column('quantity_unit', sa.String(length=10), nullable=False),
    sa.Column('price', sa.Float(), nullable=True),
    sa.Column('price_type', sa.String(length=20), nullable=False),
    sa.Column('start_date', sa.Date(), nullable=False),
    sa.Column('term_months', sa.Integer(), nullable=False),
    sa.Column('shape', sa.String(length=20), nullable=False),
    sa.Column('firmness', sa.String(length=12), nullable=False),
    sa.Column('expires_at', sa.DateTime(), nullable=True),
    sa.Column('conditions', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('responded_by_id', sa.Integer(), nullable=True),
    sa.Column('responded_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['author_id'], ['brk_members.id'], name=op.f('fk_brk_proposals_author_id_brk_members')),
    sa.ForeignKeyConstraint(['responded_by_id'], ['brk_members.id'], name=op.f('fk_brk_proposals_responded_by_id_brk_members')),
    sa.ForeignKeyConstraint(['room_id'], ['brk_rooms.id'], name=op.f('fk_brk_proposals_room_id_brk_rooms'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_brk_proposals_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_brk_proposals')),
    sa.UniqueConstraint('room_id', 'seq', name='uq_brk_proposals_room_seq')
    )
    with op.batch_alter_table('brk_proposals', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_brk_proposals_author_id'), ['author_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_brk_proposals_room_id'), ['room_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_brk_proposals_workspace_id'), ['workspace_id'], unique=False)

    with op.batch_alter_table('brk_listings', schema=None) as batch_op:
        batch_op.add_column(sa.Column('firmness', sa.String(length=12), server_default='indicative', nullable=False))
        batch_op.add_column(sa.Column('firm_until', sa.DateTime(), nullable=True))

    with op.batch_alter_table('brk_messages', schema=None) as batch_op:
        batch_op.add_column(sa.Column('proposal_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_brk_messages_proposal_id'), ['proposal_id'], unique=False)
        batch_op.create_foreign_key(batch_op.f('fk_brk_messages_proposal_id_brk_proposals'), 'brk_proposals',
                                    ['proposal_id'], ['id'], ondelete='SET NULL')


def downgrade():
    with op.batch_alter_table('brk_messages', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_brk_messages_proposal_id_brk_proposals'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_brk_messages_proposal_id'))
        batch_op.drop_column('proposal_id')

    with op.batch_alter_table('brk_listings', schema=None) as batch_op:
        batch_op.drop_column('firm_until')
        batch_op.drop_column('firmness')

    with op.batch_alter_table('brk_proposals', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_brk_proposals_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_brk_proposals_room_id'))
        batch_op.drop_index(batch_op.f('ix_brk_proposals_author_id'))

    op.drop_table('brk_proposals')
