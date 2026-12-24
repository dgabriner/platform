"""commodities: lineage columns, watchlists, suppliers, quotes, consumption, mill profile

Revision ID: 0040_cmd_procurement
Revises: 0039_brk_brokerage
Create Date: 2026-12-23 20:00:00

Additive only. New nullable columns on cmd_commodities use ADD COLUMN. New tables hold
named watchlists, suppliers, quotes, monthly use, and one mill profile per workspace.
"""
from alembic import op
import sqlalchemy as sa


revision = "0040_cmd_procurement"
down_revision = "0039_brk_brokerage"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("cmd_commodities", sa.Column("price_basis", sa.String(length=40), nullable=True))
    op.add_column("cmd_commodities", sa.Column("currency", sa.String(length=8), nullable=True))
    op.add_column("cmd_commodities", sa.Column("frequency", sa.String(length=40), nullable=True))
    op.add_column("cmd_commodities", sa.Column("display_unit", sa.String(length=40), nullable=True))
    op.add_column("cmd_commodities", sa.Column("lineage_note", sa.Text(), nullable=True))

    op.create_table(
        "cmd_watch_lists",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_cmd_watch_lists_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cmd_watch_lists")),
        sa.UniqueConstraint("workspace_id", "name", name="uq_cmd_watch_lists_workspace_id_name"),
    )
    op.create_index(op.f("ix_cmd_watch_lists_workspace_id"), "cmd_watch_lists", ["workspace_id"], unique=False)

    op.create_table(
        "cmd_watch_list_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("watch_list_id", sa.Integer(), nullable=False),
        sa.Column("commodity_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["watch_list_id"], ["cmd_watch_lists.id"],
                                name=op.f("fk_cmd_watch_list_items_watch_list_id_cmd_watch_lists"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["commodity_id"], ["cmd_commodities.id"],
                                name=op.f("fk_cmd_watch_list_items_commodity_id_cmd_commodities"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_cmd_watch_list_items_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cmd_watch_list_items")),
        sa.UniqueConstraint("watch_list_id", "commodity_id", name="uq_cmd_watch_list_items_list_commodity"),
    )
    op.create_index(op.f("ix_cmd_watch_list_items_watch_list_id"), "cmd_watch_list_items", ["watch_list_id"], unique=False)
    op.create_index(op.f("ix_cmd_watch_list_items_commodity_id"), "cmd_watch_list_items", ["commodity_id"], unique=False)
    op.create_index(op.f("ix_cmd_watch_list_items_workspace_id"), "cmd_watch_list_items", ["workspace_id"], unique=False)

    op.create_table(
        "cmd_suppliers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("contact", sa.String(length=200), nullable=True),
        sa.Column("lead_time_days", sa.Integer(), nullable=True),
        sa.Column("min_order_note", sa.String(length=200), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_cmd_suppliers_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cmd_suppliers")),
        sa.UniqueConstraint("workspace_id", "name", name="uq_cmd_suppliers_workspace_id_name"),
    )
    op.create_index(op.f("ix_cmd_suppliers_workspace_id"), "cmd_suppliers", ["workspace_id"], unique=False)

    op.create_table(
        "cmd_supplier_quotes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("supplier_id", sa.Integer(), nullable=False),
        sa.Column("commodity_id", sa.Integer(), nullable=True),
        sa.Column("quoted_on", sa.Date(), nullable=False),
        sa.Column("package_qty", sa.Float(), nullable=False),
        sa.Column("package_unit", sa.String(length=40), nullable=False),
        sa.Column("package_price", sa.Float(), nullable=False),
        sa.Column("freight", sa.Float(), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["supplier_id"], ["cmd_suppliers.id"],
                                name=op.f("fk_cmd_supplier_quotes_supplier_id_cmd_suppliers"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["commodity_id"], ["cmd_commodities.id"],
                                name=op.f("fk_cmd_supplier_quotes_commodity_id_cmd_commodities"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_cmd_supplier_quotes_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cmd_supplier_quotes")),
    )
    op.create_index(op.f("ix_cmd_supplier_quotes_supplier_id"), "cmd_supplier_quotes", ["supplier_id"], unique=False)
    op.create_index(op.f("ix_cmd_supplier_quotes_commodity_id"), "cmd_supplier_quotes", ["commodity_id"], unique=False)
    op.create_index(op.f("ix_cmd_supplier_quotes_workspace_id"), "cmd_supplier_quotes", ["workspace_id"], unique=False)

    op.create_table(
        "cmd_consumption",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("commodity_id", sa.Integer(), nullable=False),
        sa.Column("monthly_qty", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(length=40), nullable=False),
        sa.Column("inventory_qty", sa.Float(), nullable=False),
        sa.Column("purchase_every_days", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["commodity_id"], ["cmd_commodities.id"],
                                name=op.f("fk_cmd_consumption_commodity_id_cmd_commodities"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_cmd_consumption_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cmd_consumption")),
        sa.UniqueConstraint("workspace_id", "commodity_id", name="uq_cmd_consumption_workspace_commodity"),
    )
    op.create_index(op.f("ix_cmd_consumption_commodity_id"), "cmd_consumption", ["commodity_id"], unique=False)
    op.create_index(op.f("ix_cmd_consumption_workspace_id"), "cmd_consumption", ["workspace_id"], unique=False)

    op.create_table(
        "cmd_mill_profiles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("flour_lb_month", sa.Float(), nullable=False),
        sa.Column("extraction_rate", sa.Float(), nullable=False),
        sa.Column("throughput_lb_hour", sa.Float(), nullable=False),
        sa.Column("equipment_cost", sa.Float(), nullable=False),
        sa.Column("equipment_life_lb", sa.Float(), nullable=False),
        sa.Column("kwh_per_flour_lb", sa.Float(), nullable=False),
        sa.Column("labor_hours_per_flour_lb", sa.Float(), nullable=False),
        sa.Column("labor_rate", sa.Float(), nullable=False),
        sa.Column("maintenance_per_flour_lb", sa.Float(), nullable=False),
        sa.Column("transport_per_wheat_lb", sa.Float(), nullable=False),
        sa.Column("wheat_price_per_lb", sa.Float(), nullable=True),
        sa.Column("flour_price_per_lb", sa.Float(), nullable=True),
        sa.Column("electricity_price_per_kwh", sa.Float(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_cmd_mill_profiles_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cmd_mill_profiles")),
        sa.UniqueConstraint("workspace_id", name="uq_cmd_mill_profiles_workspace_id"),
    )
    op.create_index(op.f("ix_cmd_mill_profiles_workspace_id"), "cmd_mill_profiles", ["workspace_id"], unique=False)


def downgrade():
    op.drop_index(op.f("ix_cmd_mill_profiles_workspace_id"), table_name="cmd_mill_profiles")
    op.drop_table("cmd_mill_profiles")
    op.drop_index(op.f("ix_cmd_consumption_workspace_id"), table_name="cmd_consumption")
    op.drop_index(op.f("ix_cmd_consumption_commodity_id"), table_name="cmd_consumption")
    op.drop_table("cmd_consumption")
    op.drop_index(op.f("ix_cmd_supplier_quotes_workspace_id"), table_name="cmd_supplier_quotes")
    op.drop_index(op.f("ix_cmd_supplier_quotes_commodity_id"), table_name="cmd_supplier_quotes")
    op.drop_index(op.f("ix_cmd_supplier_quotes_supplier_id"), table_name="cmd_supplier_quotes")
    op.drop_table("cmd_supplier_quotes")
    op.drop_index(op.f("ix_cmd_suppliers_workspace_id"), table_name="cmd_suppliers")
    op.drop_table("cmd_suppliers")
    op.drop_index(op.f("ix_cmd_watch_list_items_workspace_id"), table_name="cmd_watch_list_items")
    op.drop_index(op.f("ix_cmd_watch_list_items_commodity_id"), table_name="cmd_watch_list_items")
    op.drop_index(op.f("ix_cmd_watch_list_items_watch_list_id"), table_name="cmd_watch_list_items")
    op.drop_table("cmd_watch_list_items")
    op.drop_index(op.f("ix_cmd_watch_lists_workspace_id"), table_name="cmd_watch_lists")
    op.drop_table("cmd_watch_lists")
    with op.batch_alter_table("cmd_commodities") as batch:
        batch.drop_column("lineage_note")
        batch.drop_column("display_unit")
        batch.drop_column("frequency")
        batch.drop_column("currency")
        batch.drop_column("price_basis")
