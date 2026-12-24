"""projects: goals, milestones, checklists, costs, notes, assignments, OS links

Revision ID: 0045_pb_os_links
Revises: 0039_brk_brokerage
Create Date: 2026-12-24

Additive only. Folds the Projects Today schema into reserved slot 0045.
Existing projects and tasks keep working with defaults.
"""
from alembic import op
import sqlalchemy as sa


revision = "0045_pb_os_links"
down_revision = "0039_brk_brokerage"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('pb_goals',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('area', sa.String(length=200), nullable=True),
    sa.Column('status', sa.String(length=40), nullable=False),
    sa.Column('target_date', sa.Date(), nullable=True),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_pb_goals_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_pb_goals'))
    )
    with op.batch_alter_table('pb_goals', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_pb_goals_workspace_id'), ['workspace_id'], unique=False)

    op.create_table('pb_milestones',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('project_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('status', sa.String(length=40), nullable=False),
    sa.Column('due_date', sa.Date(), nullable=True),
    sa.Column('sort_order', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['pb_projects.id'], name=op.f('fk_pb_milestones_project_id_pb_projects'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_pb_milestones_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_pb_milestones'))
    )
    with op.batch_alter_table('pb_milestones', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_pb_milestones_project_id'), ['project_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_pb_milestones_workspace_id'), ['workspace_id'], unique=False)

    op.create_table('pb_checklist_items',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('task_id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('done', sa.Boolean(), nullable=False),
    sa.Column('sort_order', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['task_id'], ['pb_tasks.id'], name=op.f('fk_pb_checklist_items_task_id_pb_tasks'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_pb_checklist_items_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_pb_checklist_items'))
    )
    with op.batch_alter_table('pb_checklist_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_pb_checklist_items_task_id'), ['task_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_pb_checklist_items_workspace_id'), ['workspace_id'], unique=False)

    op.create_table('pb_cost_items',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('project_id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('spend_kind', sa.String(length=40), nullable=False),
    sa.Column('category', sa.String(length=40), nullable=False),
    sa.Column('amount', sa.Float(), nullable=False),
    sa.Column('vendor', sa.String(length=200), nullable=True),
    sa.Column('needed_by', sa.Date(), nullable=True),
    sa.Column('paid_on', sa.Date(), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['pb_projects.id'], name=op.f('fk_pb_cost_items_project_id_pb_projects'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_pb_cost_items_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_pb_cost_items'))
    )
    with op.batch_alter_table('pb_cost_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_pb_cost_items_project_id'), ['project_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_pb_cost_items_workspace_id'), ['workspace_id'], unique=False)

    op.create_table('pb_notes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=40), nullable=False),
    sa.Column('body', sa.Text(), nullable=True),
    sa.Column('project_id', sa.Integer(), nullable=True),
    sa.Column('task_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['pb_projects.id'], name=op.f('fk_pb_notes_project_id_pb_projects'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['task_id'], ['pb_tasks.id'], name=op.f('fk_pb_notes_task_id_pb_tasks'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_pb_notes_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_pb_notes'))
    )
    with op.batch_alter_table('pb_notes', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_pb_notes_project_id'), ['project_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_pb_notes_task_id'), ['task_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_pb_notes_workspace_id'), ['workspace_id'], unique=False)

    op.create_table('pb_assignments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('task_id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('spec', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=40), nullable=False),
    sa.Column('required_inputs', sa.Text(), nullable=True),
    sa.Column('allowed_actions', sa.Text(), nullable=True),
    sa.Column('acceptance', sa.Text(), nullable=True),
    sa.Column('output_ref', sa.Text(), nullable=True),
    sa.Column('error_report', sa.Text(), nullable=True),
    sa.Column('retry_count', sa.Integer(), nullable=True),
    sa.Column('usage_units', sa.Float(), nullable=True),
    sa.Column('cost', sa.Float(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['task_id'], ['pb_tasks.id'], name=op.f('fk_pb_assignments_task_id_pb_tasks'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_pb_assignments_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_pb_assignments'))
    )
    with op.batch_alter_table('pb_assignments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_pb_assignments_task_id'), ['task_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_pb_assignments_workspace_id'), ['workspace_id'], unique=False)

    with op.batch_alter_table("pb_projects", schema=None) as batch_op:
        batch_op.add_column(sa.Column("kind", sa.String(length=20), server_default="project", nullable=False))
        batch_op.add_column(sa.Column("parent_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("goal_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("health", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("contingency", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("owner_name", sa.String(length=120), nullable=True))
        batch_op.create_index("ix_pb_projects_parent_id", ["parent_id"], unique=False)
        batch_op.create_index("ix_pb_projects_goal_id", ["goal_id"], unique=False)
        batch_op.create_foreign_key("fk_pb_projects_parent_id", "pb_projects", ["parent_id"], ["id"],
                                    ondelete="SET NULL")
        batch_op.create_foreign_key("fk_pb_projects_goal_id", "pb_goals", ["goal_id"], ["id"],
                                    ondelete="SET NULL")
    with op.batch_alter_table("pb_tasks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("parent_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("milestone_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("assignee", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("recurrence", sa.String(length=20), server_default="none", nullable=False))
        batch_op.add_column(sa.Column("blocked_reason", sa.String(length=300), nullable=True))
        batch_op.add_column(sa.Column("source_app", sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column("source_ref", sa.String(length=120), nullable=True))
        batch_op.create_index("ix_pb_tasks_parent_id", ["parent_id"], unique=False)
        batch_op.create_index("ix_pb_tasks_milestone_id", ["milestone_id"], unique=False)
        batch_op.create_foreign_key("fk_pb_tasks_parent_id", "pb_tasks", ["parent_id"], ["id"],
                                    ondelete="SET NULL")
        batch_op.create_foreign_key("fk_pb_tasks_milestone_id", "pb_milestones", ["milestone_id"], ["id"],
                                    ondelete="SET NULL")
    op.create_table(
        "pb_task_deps",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("depends_on_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["pb_tasks.id"], name="fk_pb_task_deps_task_id", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["depends_on_id"], ["pb_tasks.id"], name="fk_pb_task_deps_depends_on_id",
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name="fk_pb_task_deps_workspace_id"),
        sa.PrimaryKeyConstraint("id", name="pk_pb_task_deps"),
        sa.UniqueConstraint("task_id", "depends_on_id", name="uq_pb_task_deps_pair"),
    )
    with op.batch_alter_table("pb_task_deps", schema=None) as batch_op:
        batch_op.create_index("ix_pb_task_deps_task_id", ["task_id"], unique=False)
        batch_op.create_index("ix_pb_task_deps_depends_on_id", ["depends_on_id"], unique=False)
        batch_op.create_index("ix_pb_task_deps_workspace_id", ["workspace_id"], unique=False)


def downgrade():
    with op.batch_alter_table("pb_task_deps", schema=None) as batch_op:
        batch_op.drop_index("ix_pb_task_deps_workspace_id")
        batch_op.drop_index("ix_pb_task_deps_depends_on_id")
        batch_op.drop_index("ix_pb_task_deps_task_id")
    op.drop_table("pb_task_deps")
    with op.batch_alter_table("pb_tasks", schema=None) as batch_op:
        batch_op.drop_constraint("fk_pb_tasks_milestone_id", type_="foreignkey")
        batch_op.drop_constraint("fk_pb_tasks_parent_id", type_="foreignkey")
        batch_op.drop_index("ix_pb_tasks_milestone_id")
        batch_op.drop_index("ix_pb_tasks_parent_id")
        batch_op.drop_column("source_ref")
        batch_op.drop_column("source_app")
        batch_op.drop_column("blocked_reason")
        batch_op.drop_column("recurrence")
        batch_op.drop_column("assignee")
        batch_op.drop_column("milestone_id")
        batch_op.drop_column("parent_id")
    with op.batch_alter_table("pb_projects", schema=None) as batch_op:
        batch_op.drop_constraint("fk_pb_projects_goal_id", type_="foreignkey")
        batch_op.drop_constraint("fk_pb_projects_parent_id", type_="foreignkey")
        batch_op.drop_index("ix_pb_projects_goal_id")
        batch_op.drop_index("ix_pb_projects_parent_id")
        batch_op.drop_column("owner_name")
        batch_op.drop_column("contingency")
        batch_op.drop_column("health")
        batch_op.drop_column("goal_id")
        batch_op.drop_column("parent_id")
        batch_op.drop_column("kind")

    with op.batch_alter_table('pb_assignments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_pb_assignments_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_pb_assignments_task_id'))
    op.drop_table('pb_assignments')

    with op.batch_alter_table('pb_notes', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_pb_notes_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_pb_notes_task_id'))
        batch_op.drop_index(batch_op.f('ix_pb_notes_project_id'))
    op.drop_table('pb_notes')

    with op.batch_alter_table('pb_cost_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_pb_cost_items_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_pb_cost_items_project_id'))
    op.drop_table('pb_cost_items')

    with op.batch_alter_table('pb_checklist_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_pb_checklist_items_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_pb_checklist_items_task_id'))
    op.drop_table('pb_checklist_items')

    with op.batch_alter_table('pb_milestones', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_pb_milestones_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_pb_milestones_project_id'))
    op.drop_table('pb_milestones')

    with op.batch_alter_table('pb_goals', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_pb_goals_workspace_id'))
    op.drop_table('pb_goals')
