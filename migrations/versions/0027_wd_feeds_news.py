"""worlddata feeds and news items

Revision ID: 0027_wd_feeds_news
Revises: 0026_wd_worlddata
Create Date: 2026-10-06 14:05:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '0027_wd_feeds_news'
down_revision = '0026_wd_worlddata'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('wd_feeds',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('kind', sa.String(length=40), nullable=False),
        sa.Column('url', sa.String(length=1000), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('poll_minutes', sa.Integer(), nullable=False),
        sa.Column('last_fetched_at', sa.DateTime(), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('workspace_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'],
                                name=op.f('fk_wd_feeds_workspace_id_workspaces')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_wd_feeds'))
    )
    with op.batch_alter_table('wd_feeds', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_wd_feeds_workspace_id'), ['workspace_id'], unique=False)

    op.create_table('wd_news_items',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('feed_id', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(length=500), nullable=False),
        sa.Column('url', sa.String(length=1000), nullable=True),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('published_at', sa.DateTime(), nullable=True),
        sa.Column('fetched_at', sa.DateTime(), nullable=False),
        sa.Column('fingerprint', sa.String(length=64), nullable=False),
        sa.Column('raw_archive_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('workspace_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['feed_id'], ['wd_feeds.id'],
                                name=op.f('fk_wd_news_items_feed_id_wd_feeds'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'],
                                name=op.f('fk_wd_news_items_workspace_id_workspaces')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_wd_news_items')),
        sa.UniqueConstraint('workspace_id', 'fingerprint',
                            name='uq_wd_news_items_workspace_fingerprint')
    )
    with op.batch_alter_table('wd_news_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_wd_news_items_feed_id'), ['feed_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_wd_news_items_workspace_id'), ['workspace_id'], unique=False)


def downgrade():
    with op.batch_alter_table('wd_news_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_wd_news_items_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_wd_news_items_feed_id'))
    op.drop_table('wd_news_items')
    with op.batch_alter_table('wd_feeds', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_wd_feeds_workspace_id'))
    op.drop_table('wd_feeds')
