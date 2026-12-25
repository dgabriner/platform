"""opportunities engine: richer records, workbench, sources, findings

Revision ID: 0043_opp_engine
Revises: 0042_re_acquisition_workbench
Create Date: 2026-12-23

Additive only. Existing opp_opportunities rows keep their columns. New columns are
nullable or have a default. New tables are workspace scoped. No column is dropped
or renamed.
"""
from alembic import op
import sqlalchemy as sa


revision = "0043_opp_engine"
down_revision = "0042_re_acquisition_workbench"
branch_labels = None
depends_on = None


def _workspace_fk(table):
    return sa.ForeignKeyConstraint(
        ["workspace_id"], ["workspaces.id"],
        name=op.f(f"fk_{table}_workspace_id_workspaces"),
    )


def upgrade():
    op.create_table(
        "opp_sources",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("url", sa.String(length=1000), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("poll_minutes", sa.Integer(), nullable=False),
        sa.Column("daily_cap", sa.Integer(), nullable=False),
        sa.Column("fetches_today", sa.Integer(), nullable=False),
        sa.Column("fetch_day", sa.Date(), nullable=True),
        sa.Column("last_fetched_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("license_note", sa.String(length=400), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        _workspace_fk("opp_sources"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opp_sources")),
    )
    op.create_table(
        "opp_categories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        _workspace_fk("opp_categories"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opp_categories")),
        sa.UniqueConstraint("workspace_id", "code", name="uq_opp_categories_workspace_code"),
    )
    op.create_table(
        "opp_profiles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        _workspace_fk("opp_profiles"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opp_profiles")),
    )
    op.create_table(
        "opp_profile_facts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("profile_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=120), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("confidence", sa.String(length=40), nullable=False),
        sa.Column("sensitive", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["profile_id"], ["opp_profiles.id"],
                                name=op.f("fk_opp_profile_facts_profile_id_opp_profiles"),
                                ondelete="CASCADE"),
        _workspace_fk("opp_profile_facts"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opp_profile_facts")),
    )
    op.create_table(
        "opp_materials",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("approved", sa.Boolean(), nullable=False),
        sa.Column("tags", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        _workspace_fk("opp_materials"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opp_materials")),
    )
    op.create_table(
        "opp_saved_searches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("view_key", sa.String(length=40), nullable=True),
        sa.Column("query", sa.String(length=200), nullable=True),
        sa.Column("kinds", sa.String(length=400), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        _workspace_fk("opp_saved_searches"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opp_saved_searches")),
        sa.UniqueConstraint("workspace_id", "name", name="uq_opp_saved_searches_workspace_name"),
    )
    op.create_table(
        "opp_score_weights",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("economic_benefit", sa.Float(), nullable=False),
        sa.Column("eligibility", sa.Float(), nullable=False),
        sa.Column("strategic_relevance", sa.Float(), nullable=False),
        sa.Column("complexity", sa.Float(), nullable=False),
        sa.Column("deadline_urgency", sa.Float(), nullable=False),
        sa.Column("matching_funds", sa.Float(), nullable=False),
        sa.Column("probability", sa.Float(), nullable=False),
        sa.Column("time_to_benefit", sa.Float(), nullable=False),
        sa.Column("ongoing_obligations", sa.Float(), nullable=False),
        sa.Column("capacity", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        _workspace_fk("opp_score_weights"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opp_score_weights")),
        sa.UniqueConstraint("workspace_id", name="uq_opp_score_weights_workspace"),
    )

    with op.batch_alter_table("opp_opportunities", schema=None) as batch_op:
        batch_op.add_column(sa.Column("organization", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("categories", sa.String(length=400), nullable=True))
        batch_op.add_column(sa.Column("geography", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("business_areas", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("cycle", sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column("eligibility", sa.String(length=40), nullable=False,
                                      server_default="unknown"))
        batch_op.add_column(sa.Column("repayable", sa.Boolean(), nullable=False,
                                      server_default=sa.false()))
        batch_op.add_column(sa.Column("matching_funds", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("probability", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("time_to_benefit_days", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("ongoing_obligations", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("capacity_required", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("strategic_relevance", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("complexity", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("economic_benefit", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("follow_up_on", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("source_name", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("provenance", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("fingerprint", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("external_id", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("discovered_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("source_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("score", sa.Float(), nullable=True))
        batch_op.create_index(batch_op.f("ix_opp_opportunities_source_id"), ["source_id"], unique=False)
        batch_op.create_unique_constraint(
            "uq_opp_opportunities_workspace_fingerprint", ["workspace_id", "fingerprint"])
        batch_op.create_foreign_key(
            batch_op.f("fk_opp_opportunities_source_id_opp_sources"),
            "opp_sources", ["source_id"], ["id"], ondelete="SET NULL")

    op.execute(sa.text("UPDATE opp_opportunities SET repayable = TRUE WHERE kind = 'loan'"))
    op.execute(sa.text("UPDATE opp_opportunities SET discovered_at = created_at WHERE discovered_at IS NULL"))

    op.create_table(
        "opp_work_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("opportunity_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["opportunity_id"], ["opp_opportunities.id"],
                                name=op.f("fk_opp_work_items_opportunity_id_opp_opportunities"),
                                ondelete="CASCADE"),
        _workspace_fk("opp_work_items"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opp_work_items")),
    )
    op.create_table(
        "opp_communications",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("opportunity_id", sa.Integer(), nullable=False),
        sa.Column("happened_on", sa.Date(), nullable=True),
        sa.Column("channel", sa.String(length=40), nullable=False),
        sa.Column("direction", sa.String(length=40), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["opportunity_id"], ["opp_opportunities.id"],
                                name=op.f("fk_opp_communications_opportunity_id_opp_opportunities"),
                                ondelete="CASCADE"),
        _workspace_fk("opp_communications"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opp_communications")),
    )
    op.create_table(
        "opp_followups",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("opportunity_id", sa.Integer(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("note", sa.String(length=400), nullable=True),
        sa.Column("done", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["opportunity_id"], ["opp_opportunities.id"],
                                name=op.f("fk_opp_followups_opportunity_id_opp_opportunities"),
                                ondelete="CASCADE"),
        _workspace_fk("opp_followups"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opp_followups")),
    )
    op.create_table(
        "opp_findings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("opportunity_id", sa.Integer(), nullable=True),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("citation", sa.String(length=1000), nullable=True),
        sa.Column("confidence", sa.String(length=40), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=True),
        sa.Column("review_status", sa.String(length=40), nullable=False),
        sa.Column("provider", sa.String(length=80), nullable=False),
        sa.Column("proposed_field", sa.String(length=80), nullable=True),
        sa.Column("proposed_value", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["opportunity_id"], ["opp_opportunities.id"],
                                name=op.f("fk_opp_findings_opportunity_id_opp_opportunities"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_id"], ["opp_sources.id"],
                                name=op.f("fk_opp_findings_source_id_opp_sources"),
                                ondelete="SET NULL"),
        _workspace_fk("opp_findings"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opp_findings")),
    )

    for table in (
        "opp_sources", "opp_categories", "opp_profiles", "opp_profile_facts",
        "opp_materials", "opp_saved_searches", "opp_score_weights",
        "opp_work_items", "opp_communications", "opp_followups", "opp_findings",
    ):
        op.create_index(op.f(f"ix_{table}_workspace_id"), table, ["workspace_id"], unique=False)
    op.create_index(op.f("ix_opp_profile_facts_profile_id"), "opp_profile_facts", ["profile_id"], unique=False)
    op.create_index(op.f("ix_opp_work_items_opportunity_id"), "opp_work_items", ["opportunity_id"], unique=False)
    op.create_index(op.f("ix_opp_communications_opportunity_id"), "opp_communications", ["opportunity_id"], unique=False)
    op.create_index(op.f("ix_opp_followups_opportunity_id"), "opp_followups", ["opportunity_id"], unique=False)
    op.create_index(op.f("ix_opp_findings_opportunity_id"), "opp_findings", ["opportunity_id"], unique=False)
    op.create_index(op.f("ix_opp_findings_source_id"), "opp_findings", ["source_id"], unique=False)


def downgrade():
    op.drop_table("opp_findings")
    op.drop_table("opp_followups")
    op.drop_table("opp_communications")
    op.drop_table("opp_work_items")
    with op.batch_alter_table("opp_opportunities", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_opp_opportunities_source_id_opp_sources"), type_="foreignkey")
        batch_op.drop_constraint("uq_opp_opportunities_workspace_fingerprint", type_="unique")
        batch_op.drop_index(batch_op.f("ix_opp_opportunities_source_id"))
        for col in (
            "score", "source_id", "discovered_at", "external_id", "fingerprint", "provenance",
            "source_name", "follow_up_on", "economic_benefit", "complexity", "strategic_relevance",
            "capacity_required", "ongoing_obligations", "time_to_benefit_days", "probability",
            "matching_funds", "repayable", "eligibility", "cycle", "business_areas", "geography",
            "categories", "organization",
        ):
            batch_op.drop_column(col)
    op.drop_table("opp_score_weights")
    op.drop_table("opp_saved_searches")
    op.drop_table("opp_materials")
    op.drop_table("opp_profile_facts")
    op.drop_table("opp_profiles")
    op.drop_table("opp_categories")
    op.drop_table("opp_sources")
