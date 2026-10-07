"""worlddata related thesis edges

Revision ID: 0028_wd_related_theses
Revises: 0027_wd_feeds_news
Create Date: 2026-10-07 10:10:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '0028_wd_related_theses'
down_revision = '0027_wd_feeds_news'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('wd_related_theses',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('from_thesis_id', sa.Integer(), nullable=False),
        sa.Column('to_thesis_id', sa.Integer(), nullable=False),
        sa.Column('role', sa.String(length=40), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('workspace_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['from_thesis_id'], ['wd_theses.id'],
                                name=op.f('fk_wd_related_theses_from_thesis_id_wd_theses'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['to_thesis_id'], ['wd_theses.id'],
                                name=op.f('fk_wd_related_theses_to_thesis_id_wd_theses'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'],
                                name=op.f('fk_wd_related_theses_workspace_id_workspaces')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_wd_related_theses')),
        sa.UniqueConstraint('workspace_id', 'from_thesis_id', 'to_thesis_id',
                            name='uq_wd_related_theses_workspace_from_to')
    )
    with op.batch_alter_table('wd_related_theses', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_wd_related_theses_from_thesis_id'),
                              ['from_thesis_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_wd_related_theses_to_thesis_id'),
                              ['to_thesis_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_wd_related_theses_workspace_id'),
                              ['workspace_id'], unique=False)


def downgrade():
    with op.batch_alter_table('wd_related_theses', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_wd_related_theses_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_wd_related_theses_to_thesis_id'))
        batch_op.drop_index(batch_op.f('ix_wd_related_theses_from_thesis_id'))
    op.drop_table('wd_related_theses')
