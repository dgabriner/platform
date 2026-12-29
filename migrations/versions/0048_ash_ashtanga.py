"""ashtanga: shared reference content (series, sections, illustrations, poses, ordered positions)

Revision ID: 0048_ash_ashtanga
Revises: 0046_wd_research_os
Create Date: 2026-12-28 19:10:34.735916

Additive only (docs/specs/ash1-ashtanga-module.md). Five new `ash_` tables, nothing altered or
dropped, so the previous release keeps working on an upgraded database. The tables hold shared
reference content like the core `series` table, so they have no workspace_id on purpose; private
practice data will arrive as workspace scoped tables in a later migration. The content itself is
loaded by `flask ashtanga load` (or `flask starter-data`), not by this migration.

0048 is the number reserved in docs/migrations-reserved.md. The current main head is
0046_wd_research_os (0047_brk_negotiations sits earlier in the chain, under 0042).
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0048_ash_ashtanga'
down_revision = '0046_wd_research_os'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('ash_assets',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('key', sa.String(length=80), nullable=False),
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('media_type', sa.String(length=40), nullable=False),
    sa.Column('file_path', sa.String(length=200), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('alt_text', sa.String(length=300), nullable=True),
    sa.Column('review_status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ash_assets')),
    sa.UniqueConstraint('key', name=op.f('uq_ash_assets_key'))
    )
    op.create_table('ash_series',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=60), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('traditional_name', sa.String(length=120), nullable=True),
    sa.Column('summary', sa.Text(), nullable=True),
    sa.Column('sort_order', sa.Integer(), nullable=False),
    sa.Column('review_status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ash_series')),
    sa.UniqueConstraint('slug', name=op.f('uq_ash_series_slug'))
    )
    op.create_table('ash_poses',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=100), nullable=False),
    sa.Column('sanskrit_name', sa.String(length=160), nullable=False),
    sa.Column('english_name', sa.String(length=160), nullable=False),
    sa.Column('search_text', sa.String(length=400), nullable=False),
    sa.Column('search_loose', sa.String(length=400), nullable=False),
    sa.Column('asset_id', sa.Integer(), nullable=True),
    sa.Column('review_status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['asset_id'], ['ash_assets.id'], name=op.f('fk_ash_poses_asset_id_ash_assets')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ash_poses')),
    sa.UniqueConstraint('slug', name=op.f('uq_ash_poses_slug'))
    )
    with op.batch_alter_table('ash_poses', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ash_poses_asset_id'), ['asset_id'], unique=False)

    op.create_table('ash_sections',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('series_id', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=60), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('sort_order', sa.Integer(), nullable=False),
    sa.Column('review_status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['series_id'], ['ash_series.id'], name=op.f('fk_ash_sections_series_id_ash_series'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ash_sections')),
    sa.UniqueConstraint('series_id', 'slug', name='uq_ash_sections_series_slug'),
    sa.UniqueConstraint('series_id', 'sort_order', name='uq_ash_sections_series_order')
    )
    op.create_table('ash_positions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('source_key', sa.String(length=120), nullable=False),
    sa.Column('section_id', sa.Integer(), nullable=False),
    sa.Column('pose_id', sa.Integer(), nullable=False),
    sa.Column('sort_order', sa.Integer(), nullable=False),
    sa.Column('label', sa.String(length=120), nullable=True),
    sa.Column('english_label', sa.String(length=200), nullable=False),
    sa.Column('note', sa.Text(), nullable=False),
    sa.Column('vinyasa_count', sa.Integer(), nullable=True),
    sa.Column('breath', sa.String(length=10), nullable=True),
    sa.Column('hold_breaths', sa.Integer(), nullable=True),
    sa.Column('side', sa.String(length=10), nullable=True),
    sa.Column('review_status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.CheckConstraint("breath IS NULL OR breath IN ('inhale', 'exhale')", name=op.f('ck_ash_positions_breath')),
    sa.CheckConstraint("side IS NULL OR side IN ('left', 'right')", name=op.f('ck_ash_positions_side')),
    sa.CheckConstraint('hold_breaths IS NULL OR hold_breaths > 0', name=op.f('ck_ash_positions_hold_breaths')),
    sa.CheckConstraint('vinyasa_count IS NULL OR vinyasa_count > 0', name=op.f('ck_ash_positions_vinyasa_count')),
    sa.ForeignKeyConstraint(['pose_id'], ['ash_poses.id'], name=op.f('fk_ash_positions_pose_id_ash_poses')),
    sa.ForeignKeyConstraint(['section_id'], ['ash_sections.id'], name=op.f('fk_ash_positions_section_id_ash_sections'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ash_positions')),
    sa.UniqueConstraint('section_id', 'sort_order', name='uq_ash_positions_section_order'),
    sa.UniqueConstraint('source_key', name=op.f('uq_ash_positions_source_key'))
    )
    with op.batch_alter_table('ash_positions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ash_positions_pose_id'), ['pose_id'], unique=False)



def downgrade():
    with op.batch_alter_table('ash_positions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ash_positions_pose_id'))

    op.drop_table('ash_positions')
    op.drop_table('ash_sections')
    with op.batch_alter_table('ash_poses', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ash_poses_asset_id'))

    op.drop_table('ash_poses')
    op.drop_table('ash_series')
    op.drop_table('ash_assets')
