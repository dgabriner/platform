"""projects: goals, programs, subtasks, milestones, dependencies, source refs

Revision ID: 0046_pb_os_links
Revises: 0045_pb_assignments
Create Date: 2026-12-24

Additive only. Existing projects and tasks keep working with defaults.
"""
from alembic import op
import sqlalchemy as sa


revision = "0046_pb_os_links"
down_revision = "0045_pb_assignments"
branch_labels = None
depends_on = None


def upgrade():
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
