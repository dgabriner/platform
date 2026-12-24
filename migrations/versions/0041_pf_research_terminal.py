"""portfolio research terminal: books, cash, FX, snapshots, NAV, journal

Revision ID: 0041_pf_research_terminal
Revises: 0040_cmd_procurement
Create Date: 2026-12-23 20:00:00.000000

Additive only. New tables plus nullable columns on pf_holdings and pf_transactions.
Existing holding and transaction rows stay in place.
"""
from alembic import op
import sqlalchemy as sa


revision = "0041_pf_research_terminal"
down_revision = "0040_cmd_procurement"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "pf_portfolios",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("base_currency", sa.String(length=3), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_pf_portfolios_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pf_portfolios")),
    )
    op.create_index(op.f("ix_pf_portfolios_workspace_id"), "pf_portfolios", ["workspace_id"], unique=False)

    op.create_table(
        "pf_accounts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("portfolio_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["portfolio_id"], ["pf_portfolios.id"],
                                name=op.f("fk_pf_accounts_portfolio_id_pf_portfolios"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_pf_accounts_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pf_accounts")),
    )
    op.create_index(op.f("ix_pf_accounts_portfolio_id"), "pf_accounts", ["portfolio_id"], unique=False)
    op.create_index(op.f("ix_pf_accounts_workspace_id"), "pf_accounts", ["workspace_id"], unique=False)

    op.create_table(
        "pf_fx_rates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("usd_per_unit", sa.Float(), nullable=False),
        sa.Column("source", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_pf_fx_rates_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pf_fx_rates")),
        sa.UniqueConstraint("workspace_id", "currency", "date", name="uq_pf_fx_rates_ws_ccy_date"),
    )
    op.create_index(op.f("ix_pf_fx_rates_currency"), "pf_fx_rates", ["currency"], unique=False)
    op.create_index(op.f("ix_pf_fx_rates_date"), "pf_fx_rates", ["date"], unique=False)
    op.create_index(op.f("ix_pf_fx_rates_workspace_id"), "pf_fx_rates", ["workspace_id"], unique=False)

    op.create_table(
        "pf_cash_movements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("counterparty_account_id", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["pf_accounts.id"],
                                name=op.f("fk_pf_cash_movements_account_id_pf_accounts"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["counterparty_account_id"], ["pf_accounts.id"],
                                name=op.f("fk_pf_cash_movements_counterparty_account_id_pf_accounts"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_pf_cash_movements_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pf_cash_movements")),
    )
    op.create_index(op.f("ix_pf_cash_movements_account_id"), "pf_cash_movements", ["account_id"], unique=False)
    op.create_index(op.f("ix_pf_cash_movements_counterparty_account_id"), "pf_cash_movements",
                    ["counterparty_account_id"], unique=False)
    op.create_index(op.f("ix_pf_cash_movements_date"), "pf_cash_movements", ["date"], unique=False)
    op.create_index(op.f("ix_pf_cash_movements_workspace_id"), "pf_cash_movements", ["workspace_id"], unique=False)

    with op.batch_alter_table("pf_holdings", schema=None) as batch_op:
        batch_op.add_column(sa.Column("portfolio_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("book_account_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("currency", sa.String(length=3), nullable=True))
        batch_op.add_column(sa.Column("sector", sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column("geography", sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column("liquidity", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("quantity_source", sa.String(length=20), nullable=True))
        batch_op.create_index(batch_op.f("ix_pf_holdings_portfolio_id"), ["portfolio_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_pf_holdings_book_account_id"), ["book_account_id"], unique=False)
        batch_op.create_foreign_key(
            batch_op.f("fk_pf_holdings_portfolio_id_pf_portfolios"),
            "pf_portfolios", ["portfolio_id"], ["id"], ondelete="SET NULL")
        batch_op.create_foreign_key(
            batch_op.f("fk_pf_holdings_book_account_id_pf_accounts"),
            "pf_accounts", ["book_account_id"], ["id"], ondelete="SET NULL")

    with op.batch_alter_table("pf_transactions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("currency", sa.String(length=3), nullable=True))
        batch_op.add_column(sa.Column("fx_rate", sa.Float(), nullable=True))

    op.create_table(
        "pf_holding_snapshots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.Column("holding_id", sa.Integer(), nullable=True),
        sa.Column("symbol", sa.String(length=40), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("price", sa.Float(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["pf_accounts.id"],
                                name=op.f("fk_pf_holding_snapshots_account_id_pf_accounts"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["holding_id"], ["pf_holdings.id"],
                                name=op.f("fk_pf_holding_snapshots_holding_id_pf_holdings"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_pf_holding_snapshots_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pf_holding_snapshots")),
    )
    op.create_index(op.f("ix_pf_holding_snapshots_account_id"), "pf_holding_snapshots", ["account_id"], unique=False)
    op.create_index(op.f("ix_pf_holding_snapshots_holding_id"), "pf_holding_snapshots", ["holding_id"], unique=False)
    op.create_index(op.f("ix_pf_holding_snapshots_as_of"), "pf_holding_snapshots", ["as_of"], unique=False)
    op.create_index(op.f("ix_pf_holding_snapshots_workspace_id"), "pf_holding_snapshots", ["workspace_id"], unique=False)

    op.create_table(
        "pf_nav_points",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("portfolio_id", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("nav", sa.Float(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["portfolio_id"], ["pf_portfolios.id"],
                                name=op.f("fk_pf_nav_points_portfolio_id_pf_portfolios"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_pf_nav_points_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pf_nav_points")),
        sa.UniqueConstraint("workspace_id", "portfolio_id", "date", name="uq_pf_nav_points_ws_port_date"),
    )
    op.create_index(op.f("ix_pf_nav_points_portfolio_id"), "pf_nav_points", ["portfolio_id"], unique=False)
    op.create_index(op.f("ix_pf_nav_points_date"), "pf_nav_points", ["date"], unique=False)
    op.create_index(op.f("ix_pf_nav_points_workspace_id"), "pf_nav_points", ["workspace_id"], unique=False)

    op.create_table(
        "pf_benchmarks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("portfolio_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("symbol", sa.String(length=40), nullable=True),
        sa.Column("series_id", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["portfolio_id"], ["pf_portfolios.id"],
                                name=op.f("fk_pf_benchmarks_portfolio_id_pf_portfolios"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["series_id"], ["series.id"],
                                name=op.f("fk_pf_benchmarks_series_id_series"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_pf_benchmarks_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pf_benchmarks")),
    )
    op.create_index(op.f("ix_pf_benchmarks_portfolio_id"), "pf_benchmarks", ["portfolio_id"], unique=False)
    op.create_index(op.f("ix_pf_benchmarks_series_id"), "pf_benchmarks", ["series_id"], unique=False)
    op.create_index(op.f("ix_pf_benchmarks_workspace_id"), "pf_benchmarks", ["workspace_id"], unique=False)

    op.create_table(
        "pf_journal_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("thesis_label", sa.String(length=80), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("assumptions", sa.Text(), nullable=True),
        sa.Column("invalidation", sa.Text(), nullable=True),
        sa.Column("target_allocation", sa.Text(), nullable=True),
        sa.Column("decided_on", sa.Date(), nullable=True),
        sa.Column("review_on", sa.Date(), nullable=True),
        sa.Column("holding_id", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["holding_id"], ["pf_holdings.id"],
                                name=op.f("fk_pf_journal_entries_holding_id_pf_holdings"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_pf_journal_entries_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pf_journal_entries")),
    )
    op.create_index(op.f("ix_pf_journal_entries_holding_id"), "pf_journal_entries", ["holding_id"], unique=False)
    op.create_index(op.f("ix_pf_journal_entries_review_on"), "pf_journal_entries", ["review_on"], unique=False)
    op.create_index(op.f("ix_pf_journal_entries_workspace_id"), "pf_journal_entries", ["workspace_id"], unique=False)

    op.create_table(
        "pf_target_allocations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("portfolio_id", sa.Integer(), nullable=False),
        sa.Column("bucket", sa.String(length=80), nullable=False),
        sa.Column("target_pct", sa.Float(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["portfolio_id"], ["pf_portfolios.id"],
                                name=op.f("fk_pf_target_allocations_portfolio_id_pf_portfolios"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_pf_target_allocations_workspace_id_workspaces")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pf_target_allocations")),
    )
    op.create_index(op.f("ix_pf_target_allocations_portfolio_id"), "pf_target_allocations",
                    ["portfolio_id"], unique=False)
    op.create_index(op.f("ix_pf_target_allocations_workspace_id"), "pf_target_allocations",
                    ["workspace_id"], unique=False)


def downgrade():
    op.drop_index(op.f("ix_pf_target_allocations_workspace_id"), table_name="pf_target_allocations")
    op.drop_index(op.f("ix_pf_target_allocations_portfolio_id"), table_name="pf_target_allocations")
    op.drop_table("pf_target_allocations")
    op.drop_index(op.f("ix_pf_journal_entries_workspace_id"), table_name="pf_journal_entries")
    op.drop_index(op.f("ix_pf_journal_entries_review_on"), table_name="pf_journal_entries")
    op.drop_index(op.f("ix_pf_journal_entries_holding_id"), table_name="pf_journal_entries")
    op.drop_table("pf_journal_entries")
    op.drop_index(op.f("ix_pf_benchmarks_workspace_id"), table_name="pf_benchmarks")
    op.drop_index(op.f("ix_pf_benchmarks_series_id"), table_name="pf_benchmarks")
    op.drop_index(op.f("ix_pf_benchmarks_portfolio_id"), table_name="pf_benchmarks")
    op.drop_table("pf_benchmarks")
    op.drop_index(op.f("ix_pf_nav_points_workspace_id"), table_name="pf_nav_points")
    op.drop_index(op.f("ix_pf_nav_points_date"), table_name="pf_nav_points")
    op.drop_index(op.f("ix_pf_nav_points_portfolio_id"), table_name="pf_nav_points")
    op.drop_table("pf_nav_points")
    op.drop_index(op.f("ix_pf_holding_snapshots_workspace_id"), table_name="pf_holding_snapshots")
    op.drop_index(op.f("ix_pf_holding_snapshots_as_of"), table_name="pf_holding_snapshots")
    op.drop_index(op.f("ix_pf_holding_snapshots_holding_id"), table_name="pf_holding_snapshots")
    op.drop_index(op.f("ix_pf_holding_snapshots_account_id"), table_name="pf_holding_snapshots")
    op.drop_table("pf_holding_snapshots")
    with op.batch_alter_table("pf_transactions", schema=None) as batch_op:
        batch_op.drop_column("fx_rate")
        batch_op.drop_column("currency")
    with op.batch_alter_table("pf_holdings", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_pf_holdings_book_account_id_pf_accounts"), type_="foreignkey")
        batch_op.drop_constraint(batch_op.f("fk_pf_holdings_portfolio_id_pf_portfolios"), type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_pf_holdings_book_account_id"))
        batch_op.drop_index(batch_op.f("ix_pf_holdings_portfolio_id"))
        batch_op.drop_column("quantity_source")
        batch_op.drop_column("liquidity")
        batch_op.drop_column("geography")
        batch_op.drop_column("sector")
        batch_op.drop_column("currency")
        batch_op.drop_column("book_account_id")
        batch_op.drop_column("portfolio_id")
    op.drop_index(op.f("ix_pf_cash_movements_workspace_id"), table_name="pf_cash_movements")
    op.drop_index(op.f("ix_pf_cash_movements_date"), table_name="pf_cash_movements")
    op.drop_index(op.f("ix_pf_cash_movements_counterparty_account_id"), table_name="pf_cash_movements")
    op.drop_index(op.f("ix_pf_cash_movements_account_id"), table_name="pf_cash_movements")
    op.drop_table("pf_cash_movements")
    op.drop_index(op.f("ix_pf_fx_rates_workspace_id"), table_name="pf_fx_rates")
    op.drop_index(op.f("ix_pf_fx_rates_date"), table_name="pf_fx_rates")
    op.drop_index(op.f("ix_pf_fx_rates_currency"), table_name="pf_fx_rates")
    op.drop_table("pf_fx_rates")
    op.drop_index(op.f("ix_pf_accounts_workspace_id"), table_name="pf_accounts")
    op.drop_index(op.f("ix_pf_accounts_portfolio_id"), table_name="pf_accounts")
    op.drop_table("pf_accounts")
    op.drop_index(op.f("ix_pf_portfolios_workspace_id"), table_name="pf_portfolios")
    op.drop_table("pf_portfolios")
