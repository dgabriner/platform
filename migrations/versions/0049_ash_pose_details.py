"""ashtanga: pose details (drishti, cues, modifications, cautions) and licensed pose photos

Revision ID: 0049_ash_pose_details
Revises: 0048_ash_ashtanga
Create Date: 2026-12-29 09:41:47.904798

Additive only (docs/specs/ash2-pose-details.md). Two new `ash_` reference tables, nothing altered
or dropped. Like the other ash_ tables they are shared reference content with no workspace_id on
purpose. Rows are loaded by `flask ashtanga load`; photo files are downloaded by
`flask ashtanga fetch-photos` into a folder outside git, never stored in the database.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0049_ash_pose_details'
down_revision = '0048_ash_ashtanga'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('ash_pose_details',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('pose_id', sa.Integer(), nullable=False),
    sa.Column('summary', sa.Text(), nullable=True),
    sa.Column('drishti', sa.String(length=120), nullable=True),
    sa.Column('drishti_note', sa.Text(), nullable=True),
    sa.Column('vinyasa_entry', sa.Text(), nullable=True),
    sa.Column('how_to', sa.JSON(), nullable=False),
    sa.Column('cues', sa.JSON(), nullable=False),
    sa.Column('modifications', sa.JSON(), nullable=False),
    sa.Column('cautions', sa.JSON(), nullable=False),
    sa.Column('preparatory', sa.JSON(), nullable=False),
    sa.Column('benefits', sa.JSON(), nullable=False),
    sa.Column('common_mistakes', sa.JSON(), nullable=False),
    sa.Column('source', sa.String(length=60), nullable=False),
    sa.Column('review_status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['pose_id'], ['ash_poses.id'], name=op.f('fk_ash_pose_details_pose_id_ash_poses'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ash_pose_details')),
    sa.UniqueConstraint('pose_id', name=op.f('uq_ash_pose_details_pose_id'))
    )
    op.create_table('ash_pose_photos',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('source_key', sa.String(length=64), nullable=False),
    sa.Column('pose_id', sa.Integer(), nullable=False),
    sa.Column('rank', sa.Integer(), nullable=False),
    sa.Column('source', sa.String(length=60), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=True),
    sa.Column('page_url', sa.String(length=1000), nullable=False),
    sa.Column('download_url', sa.String(length=1000), nullable=False),
    sa.Column('creator', sa.String(length=300), nullable=True),
    sa.Column('license', sa.String(length=60), nullable=False),
    sa.Column('license_url', sa.String(length=300), nullable=True),
    sa.Column('match', sa.String(length=20), nullable=False),
    sa.Column('note', sa.String(length=300), nullable=True),
    sa.Column('file_name', sa.String(length=80), nullable=True),
    sa.Column('media_type', sa.String(length=40), nullable=True),
    sa.Column('sha256', sa.String(length=64), nullable=True),
    sa.Column('byte_size', sa.Integer(), nullable=True),
    sa.Column('fetched_at', sa.DateTime(), nullable=True),
    sa.Column('fetch_error', sa.String(length=300), nullable=True),
    sa.Column('hidden', sa.Boolean(), nullable=False),
    sa.Column('review_status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.CheckConstraint("match IN ('exact', 'close', 'base-pose')", name=op.f('ck_ash_pose_photos_match')),
    sa.CheckConstraint('rank > 0', name=op.f('ck_ash_pose_photos_rank')),
    sa.ForeignKeyConstraint(['pose_id'], ['ash_poses.id'], name=op.f('fk_ash_pose_photos_pose_id_ash_poses'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ash_pose_photos')),
    sa.UniqueConstraint('source_key', name=op.f('uq_ash_pose_photos_source_key'))
    )
    with op.batch_alter_table('ash_pose_photos', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ash_pose_photos_pose_id'), ['pose_id'], unique=False)



def downgrade():
    with op.batch_alter_table('ash_pose_photos', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ash_pose_photos_pose_id'))

    op.drop_table('ash_pose_photos')
    op.drop_table('ash_pose_details')
