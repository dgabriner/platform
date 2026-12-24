"""worlddata research OS: evidence review, thesis history, questions, forecasts, jobs

Revision ID: 0046_wd_research_os
Revises: 0040_cmd_procurement
Create Date: 2026-12-23

Additive columns and tables only. Existing evidence rows default to accepted
interpretations so current timelines stay visible. Downgrade drops the new
tables and columns.
"""
from alembic import op
import sqlalchemy as sa

revision = "0046_wd_research_os"
down_revision = "0040_cmd_procurement"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("wd_theses", sa.Column("confidence", sa.Integer(), nullable=True))
    op.add_column("wd_theses", sa.Column("next_review_at", sa.Date(), nullable=True))

    op.add_column("wd_evidence", sa.Column("published_at", sa.DateTime(), nullable=True))
    op.add_column("wd_evidence", sa.Column("source_name", sa.String(length=200), nullable=True))
    op.add_column("wd_evidence", sa.Column(
        "epistemic_kind", sa.String(length=40), nullable=False, server_default="interpretation"))
    op.add_column("wd_evidence", sa.Column(
        "credibility", sa.String(length=40), nullable=False, server_default="unknown"))
    op.add_column("wd_evidence", sa.Column(
        "review_status", sa.String(length=40), nullable=False, server_default="accepted"))
    op.add_column("wd_evidence", sa.Column("review_note", sa.Text(), nullable=True))

    op.create_table(
        "wd_thesis_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("thesis_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("domain", sa.String(length=80), nullable=True),
        sa.Column("signal", sa.String(length=40), nullable=True),
        sa.Column("confidence", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["thesis_id"], ["wd_theses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "workspace_id", "thesis_id", "version",
            name="uq_wd_thesis_versions_workspace_thesis_version"),
    )
    op.create_index("ix_wd_thesis_versions_thesis_id", "wd_thesis_versions", ["thesis_id"])
    op.create_index("ix_wd_thesis_versions_created_by", "wd_thesis_versions", ["created_by"])
    op.create_index("ix_wd_thesis_versions_workspace_id", "wd_thesis_versions", ["workspace_id"])

    op.create_table(
        "wd_research_questions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("thesis_id", sa.Integer(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("competing_with_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["competing_with_id"], ["wd_research_questions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["thesis_id"], ["wd_theses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_wd_research_questions_thesis_id", "wd_research_questions", ["thesis_id"])
    op.create_index("ix_wd_research_questions_competing_with_id", "wd_research_questions", ["competing_with_id"])
    op.create_index("ix_wd_research_questions_workspace_id", "wd_research_questions", ["workspace_id"])

    op.create_table(
        "wd_forecasts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("thesis_id", sa.Integer(), nullable=False),
        sa.Column("prediction", sa.Text(), nullable=False),
        sa.Column("horizon_end", sa.Date(), nullable=False),
        sa.Column("probability", sa.Float(), nullable=True),
        sa.Column("range_low", sa.Float(), nullable=True),
        sa.Column("range_high", sa.Float(), nullable=True),
        sa.Column("assumptions", sa.Text(), nullable=True),
        sa.Column("invalidation", sa.Text(), nullable=True),
        sa.Column("resolution_criteria", sa.Text(), nullable=True),
        sa.Column("review_on", sa.Date(), nullable=True),
        sa.Column("outcome", sa.String(length=40), nullable=False),
        sa.Column("actual_note", sa.Text(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["thesis_id"], ["wd_theses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_wd_forecasts_thesis_id", "wd_forecasts", ["thesis_id"])
    op.create_index("ix_wd_forecasts_created_by", "wd_forecasts", ["created_by"])
    op.create_index("ix_wd_forecasts_workspace_id", "wd_forecasts", ["workspace_id"])

    op.create_table(
        "wd_research_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("thesis_id", sa.Integer(), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("token_budget", sa.Integer(), nullable=False),
        sa.Column("cost_budget_cents", sa.Integer(), nullable=False),
        sa.Column("approval_required", sa.Boolean(), nullable=False),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column("manifest_json", sa.Text(), nullable=False),
        sa.Column("artifact_note", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["thesis_id"], ["wd_theses.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_wd_research_jobs_thesis_id", "wd_research_jobs", ["thesis_id"])
    op.create_index("ix_wd_research_jobs_created_by", "wd_research_jobs", ["created_by"])
    op.create_index("ix_wd_research_jobs_workspace_id", "wd_research_jobs", ["workspace_id"])


def downgrade():
    op.drop_index("ix_wd_research_jobs_workspace_id", table_name="wd_research_jobs")
    op.drop_index("ix_wd_research_jobs_created_by", table_name="wd_research_jobs")
    op.drop_index("ix_wd_research_jobs_thesis_id", table_name="wd_research_jobs")
    op.drop_table("wd_research_jobs")
    op.drop_index("ix_wd_forecasts_workspace_id", table_name="wd_forecasts")
    op.drop_index("ix_wd_forecasts_created_by", table_name="wd_forecasts")
    op.drop_index("ix_wd_forecasts_thesis_id", table_name="wd_forecasts")
    op.drop_table("wd_forecasts")
    op.drop_index("ix_wd_research_questions_workspace_id", table_name="wd_research_questions")
    op.drop_index("ix_wd_research_questions_competing_with_id", table_name="wd_research_questions")
    op.drop_index("ix_wd_research_questions_thesis_id", table_name="wd_research_questions")
    op.drop_table("wd_research_questions")
    op.drop_index("ix_wd_thesis_versions_workspace_id", table_name="wd_thesis_versions")
    op.drop_index("ix_wd_thesis_versions_created_by", table_name="wd_thesis_versions")
    op.drop_index("ix_wd_thesis_versions_thesis_id", table_name="wd_thesis_versions")
    op.drop_table("wd_thesis_versions")
    with op.batch_alter_table("wd_evidence", schema=None) as batch_op:
        batch_op.drop_column("review_note")
        batch_op.drop_column("review_status")
        batch_op.drop_column("credibility")
        batch_op.drop_column("epistemic_kind")
        batch_op.drop_column("source_name")
        batch_op.drop_column("published_at")
    with op.batch_alter_table("wd_theses", schema=None) as batch_op:
        batch_op.drop_column("next_review_at")
        batch_op.drop_column("confidence")
