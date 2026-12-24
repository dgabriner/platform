"""realestate: acquisition workbench tables

Revision ID: 0042_re_acquisition_workbench
Revises: 0041_pf_research_terminal
Create Date: 2026-12-23 20:00:00

Additive only: desk, dossier facts, saved searches, comparison sets, underwriting
scenarios and acquisition activity. Existing re_properties rows are not changed.
Legacy status values stay valid. Reserved number 0042; revises portfolio 0041.
"""
from alembic import op
import sqlalchemy as sa


revision = "0042_re_acquisition_workbench"
down_revision = "0041_pf_research_terminal"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "re_desks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("property_id", sa.Integer(), nullable=False),
        sa.Column("favorite", sa.Boolean(), nullable=False),
        sa.Column("tags", sa.String(length=400), nullable=True),
        sa.Column("contact_name", sa.String(length=200), nullable=True),
        sa.Column("contact_phone", sa.String(length=40), nullable=True),
        sa.Column("contact_email", sa.String(length=200), nullable=True),
        sa.Column("follow_up_on", sa.Date(), nullable=True),
        sa.Column("drive_method", sa.String(length=20), nullable=True),
        sa.Column("straight_line_miles", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["property_id"], ["re_properties.id"],
                                name=op.f("fk_re_desks_property_id_re_properties"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_re_desks_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_re_desks")),
        sa.UniqueConstraint("property_id", name="uq_re_desks_property_id"),
    )
    with op.batch_alter_table("re_desks", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_re_desks_property_id"), ["property_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_re_desks_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "re_dossier_facts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("property_id", sa.Integer(), nullable=False),
        sa.Column("field_key", sa.String(length=40), nullable=False),
        sa.Column("value_text", sa.String(length=500), nullable=True),
        sa.Column("fact_kind", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=200), nullable=True),
        sa.Column("as_of", sa.Date(), nullable=True),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["property_id"], ["re_properties.id"],
                                name=op.f("fk_re_dossier_facts_property_id_re_properties"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_re_dossier_facts_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_re_dossier_facts")),
        sa.UniqueConstraint("property_id", "field_key", name="uq_re_dossier_facts_property_field"),
    )
    with op.batch_alter_table("re_dossier_facts", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_re_dossier_facts_property_id"), ["property_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_re_dossier_facts_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "re_saved_searches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("query_string", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_re_saved_searches_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_re_saved_searches")),
    )
    with op.batch_alter_table("re_saved_searches", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_re_saved_searches_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "re_compare_sets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_re_compare_sets_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_re_compare_sets")),
    )
    with op.batch_alter_table("re_compare_sets", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_re_compare_sets_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "re_compare_members",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("set_id", sa.Integer(), nullable=False),
        sa.Column("property_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["property_id"], ["re_properties.id"],
                                name=op.f("fk_re_compare_members_property_id_re_properties"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["set_id"], ["re_compare_sets.id"],
                                name=op.f("fk_re_compare_members_set_id_re_compare_sets"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_re_compare_members_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_re_compare_members")),
        sa.UniqueConstraint("set_id", "property_id", name="uq_re_compare_members_set_property"),
    )
    with op.batch_alter_table("re_compare_members", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_re_compare_members_property_id"), ["property_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_re_compare_members_set_id"), ["set_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_re_compare_members_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "re_scenarios",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("property_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("financing_kind", sa.String(length=20), nullable=False),
        sa.Column("purchase_price", sa.Float(), nullable=True),
        sa.Column("down_payment_pct", sa.Float(), nullable=True),
        sa.Column("loan_rate_pct", sa.Float(), nullable=True),
        sa.Column("loan_term_years", sa.Integer(), nullable=True),
        sa.Column("closing_cost", sa.Float(), nullable=True),
        sa.Column("rehab_cost", sa.Float(), nullable=True),
        sa.Column("tax_annual", sa.Float(), nullable=True),
        sa.Column("insurance_annual", sa.Float(), nullable=True),
        sa.Column("utilities_monthly", sa.Float(), nullable=True),
        sa.Column("opex_monthly", sa.Float(), nullable=True),
        sa.Column("rent_monthly", sa.Float(), nullable=True),
        sa.Column("vacancy_pct", sa.Float(), nullable=True),
        sa.Column("capex_annual", sa.Float(), nullable=True),
        sa.Column("hold_years", sa.Integer(), nullable=True),
        sa.Column("resale_price", sa.Float(), nullable=True),
        sa.Column("selling_cost_pct", sa.Float(), nullable=True),
        sa.Column("target_coc_pct", sa.Float(), nullable=True),
        sa.Column("target_dscr", sa.Float(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["property_id"], ["re_properties.id"],
                                name=op.f("fk_re_scenarios_property_id_re_properties"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_re_scenarios_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_re_scenarios")),
    )
    with op.batch_alter_table("re_scenarios", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_re_scenarios_property_id"), ["property_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_re_scenarios_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "re_activities",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("property_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("body", sa.String(length=500), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("done", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["property_id"], ["re_properties.id"],
                                name=op.f("fk_re_activities_property_id_re_properties"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_re_activities_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_re_activities")),
    )
    with op.batch_alter_table("re_activities", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_re_activities_property_id"), ["property_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_re_activities_workspace_id"), ["workspace_id"], unique=False)


def downgrade():
    with op.batch_alter_table("re_activities", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_re_activities_workspace_id"))
        batch_op.drop_index(batch_op.f("ix_re_activities_property_id"))
    op.drop_table("re_activities")

    with op.batch_alter_table("re_scenarios", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_re_scenarios_workspace_id"))
        batch_op.drop_index(batch_op.f("ix_re_scenarios_property_id"))
    op.drop_table("re_scenarios")

    with op.batch_alter_table("re_compare_members", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_re_compare_members_workspace_id"))
        batch_op.drop_index(batch_op.f("ix_re_compare_members_set_id"))
        batch_op.drop_index(batch_op.f("ix_re_compare_members_property_id"))
    op.drop_table("re_compare_members")

    with op.batch_alter_table("re_compare_sets", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_re_compare_sets_workspace_id"))
    op.drop_table("re_compare_sets")

    with op.batch_alter_table("re_saved_searches", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_re_saved_searches_workspace_id"))
    op.drop_table("re_saved_searches")

    with op.batch_alter_table("re_dossier_facts", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_re_dossier_facts_workspace_id"))
        batch_op.drop_index(batch_op.f("ix_re_dossier_facts_property_id"))
    op.drop_table("re_dossier_facts")

    with op.batch_alter_table("re_desks", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_re_desks_workspace_id"))
        batch_op.drop_index(batch_op.f("ix_re_desks_property_id"))
    op.drop_table("re_desks")
