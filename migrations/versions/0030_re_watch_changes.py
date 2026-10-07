"""realestate C7: watch areas, change log, listing fields

Revision ID: 0030_re_watch_changes
Revises: 0029_pf_transactions
Create Date: 2026-10-07 16:24:55.396056

Additive only: two new tables (re_watch_areas, re_changes) and six nullable or defaulted columns
on re_properties (kind defaults to 'listing' for existing rows). Existing rows are not changed.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0030_re_watch_changes'
down_revision = '0029_pf_transactions'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('re_watch_areas',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('center_lat', sa.Float(), nullable=False),
    sa.Column('center_lon', sa.Float(), nullable=False),
    sa.Column('radius_miles', sa.Float(), nullable=False),
    sa.Column('max_price', sa.Float(), nullable=True),
    sa.Column('min_acreage', sa.Float(), nullable=True),
    sa.Column('max_price_per_acre', sa.Float(), nullable=True),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_re_watch_areas_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_re_watch_areas'))
    )
    with op.batch_alter_table('re_watch_areas', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_re_watch_areas_workspace_id'), ['workspace_id'], unique=False)

    op.create_table('re_changes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('property_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('old_value', sa.String(length=200), nullable=True),
    sa.Column('new_value', sa.String(length=200), nullable=True),
    sa.Column('price', sa.Float(), nullable=True),
    sa.Column('watch_area_id', sa.Integer(), nullable=True),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('observed_on', sa.Date(), nullable=False),
    sa.Column('alert', sa.Boolean(), nullable=False),
    sa.Column('notified_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['property_id'], ['re_properties.id'], name=op.f('fk_re_changes_property_id_re_properties'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['watch_area_id'], ['re_watch_areas.id'], name=op.f('fk_re_changes_watch_area_id_re_watch_areas'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_re_changes_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_re_changes'))
    )
    with op.batch_alter_table('re_changes', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_re_changes_notified_at'), ['notified_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_re_changes_property_id'), ['property_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_re_changes_watch_area_id'), ['watch_area_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_re_changes_workspace_id'), ['workspace_id'], unique=False)

    with op.batch_alter_table('re_properties', schema=None) as batch_op:
        batch_op.add_column(sa.Column('kind', sa.String(length=20), server_default='listing', nullable=False))
        batch_op.add_column(sa.Column('apn', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('listing_status', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('source', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('source_ref', sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column('source_updated_on', sa.Date(), nullable=True))
        batch_op.create_index(batch_op.f('ix_re_properties_source_ref'), ['source_ref'], unique=False)


def downgrade():
    with op.batch_alter_table('re_properties', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_re_properties_source_ref'))
        batch_op.drop_column('source_updated_on')
        batch_op.drop_column('source_ref')
        batch_op.drop_column('source')
        batch_op.drop_column('listing_status')
        batch_op.drop_column('apn')
        batch_op.drop_column('kind')

    with op.batch_alter_table('re_changes', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_re_changes_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_re_changes_watch_area_id'))
        batch_op.drop_index(batch_op.f('ix_re_changes_property_id'))
        batch_op.drop_index(batch_op.f('ix_re_changes_notified_at'))

    op.drop_table('re_changes')
    with op.batch_alter_table('re_watch_areas', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_re_watch_areas_workspace_id'))

    op.drop_table('re_watch_areas')
