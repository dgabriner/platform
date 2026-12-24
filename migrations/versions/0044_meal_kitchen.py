"""meals kitchen: recipe structure, versions, nutrition targets, leftovers, prices, experiments, events

Revision ID: 0044_meal_kitchen
Revises: 0040_cmd_procurement
Create Date: 2026-12-23 20:00:00

Additive only. New meal_ tables and nullable or defaulted columns on existing recipe, ingredient,
pantry, plan and shopping tables. Downgrade drops the new tables and columns.
"""
from alembic import op
import sqlalchemy as sa


revision = "0044_meal_kitchen"
down_revision = "0040_cmd_procurement"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("meal_recipes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("cook_minutes", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("rest_minutes", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("ferment_minutes", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("yield_amount", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("yield_unit", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("serving_grams", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("source_name", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("source_url", sa.String(length=500), nullable=True))
        batch_op.add_column(sa.Column("allergens", sa.String(length=300), nullable=True))
        batch_op.add_column(sa.Column("dietary", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("equipment", sa.String(length=300), nullable=True))
        batch_op.add_column(sa.Column("notes", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("rating", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="1"))

    op.create_table(
        "meal_ingredient_groups",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("notes", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["recipe_id"], ["meal_recipes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("meal_ingredient_groups", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_ingredient_groups_recipe_id"), ["recipe_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_ingredient_groups_workspace_id"), ["workspace_id"], unique=False)

    with op.batch_alter_table("meal_recipe_ingredients", schema=None) as batch_op:
        batch_op.add_column(sa.Column("group_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("baker_role", sa.String(length=20), nullable=True))
        batch_op.create_index(batch_op.f("ix_meal_recipe_ingredients_group_id"), ["group_id"], unique=False)
        batch_op.create_foreign_key("fk_meal_recipe_ingredients_group_id", "meal_ingredient_groups",
                                    ["group_id"], ["id"], ondelete="SET NULL")

    op.create_table(
        "meal_recipe_steps",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("instruction", sa.Text(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("temperature_c", sa.Float(), nullable=True),
        sa.Column("depends_on_id", sa.Integer(), nullable=True),
        sa.Column("equipment", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["recipe_id"], ["meal_recipes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["group_id"], ["meal_ingredient_groups.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["depends_on_id"], ["meal_recipe_steps.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("meal_recipe_steps", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_recipe_steps_recipe_id"), ["recipe_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_recipe_steps_group_id"), ["group_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_recipe_steps_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "meal_recipe_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("snapshot", sa.Text(), nullable=False),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["recipe_id"], ["meal_recipes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("recipe_id", "version", name="uq_meal_recipe_versions_recipe_id_version"),
    )
    with op.batch_alter_table("meal_recipe_versions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_recipe_versions_recipe_id"), ["recipe_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_recipe_versions_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "meal_recipe_notes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=True),
        sa.Column("rating", sa.Integer(), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("result", sa.String(length=40), nullable=True),
        sa.Column("cooked_on", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["recipe_id"], ["meal_recipes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("meal_recipe_notes", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_recipe_notes_recipe_id"), ["recipe_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_recipe_notes_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "meal_substitutions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=True),
        sa.Column("food_id", sa.Integer(), nullable=False),
        sa.Column("substitute_food_id", sa.Integer(), nullable=False),
        sa.Column("ratio", sa.Float(), nullable=False),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["recipe_id"], ["meal_recipes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["food_id"], ["meal_foods.id"]),
        sa.ForeignKeyConstraint(["substitute_food_id"], ["meal_foods.id"]),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("meal_substitutions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_substitutions_recipe_id"), ["recipe_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_substitutions_food_id"), ["food_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_substitutions_substitute_food_id"), ["substitute_food_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_substitutions_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "meal_nutrition_targets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("day_kind", sa.String(length=20), nullable=False),
        sa.Column("person_label", sa.String(length=80), nullable=False),
        sa.Column("kcal_min", sa.Float(), nullable=True),
        sa.Column("kcal_max", sa.Float(), nullable=True),
        sa.Column("protein_g", sa.Float(), nullable=True),
        sa.Column("carb_g", sa.Float(), nullable=True),
        sa.Column("fat_g", sa.Float(), nullable=True),
        sa.Column("fiber_g", sa.Float(), nullable=True),
        sa.Column("sodium_mg", sa.Float(), nullable=True),
        sa.Column("notes", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "day_kind", "person_label",
                            name="uq_meal_nutrition_targets_ws_kind_person"),
    )
    with op.batch_alter_table("meal_nutrition_targets", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_nutrition_targets_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "meal_day_kinds",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("notes", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "day", name="uq_meal_day_kinds_workspace_id_day"),
    )
    with op.batch_alter_table("meal_day_kinds", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_day_kinds_workspace_id"), ["workspace_id"], unique=False)

    with op.batch_alter_table("meal_pantry_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("location", sa.String(length=20), nullable=False, server_default="pantry"))
        batch_op.add_column(sa.Column("purchased_on", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("expires_on", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("leftover", sa.Boolean(), nullable=False, server_default=sa.false()))

    op.create_table(
        "meal_leftovers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=False),
        sa.Column("servings", sa.Float(), nullable=False),
        sa.Column("location", sa.String(length=20), nullable=False),
        sa.Column("stored_on", sa.Date(), nullable=True),
        sa.Column("expires_on", sa.Date(), nullable=True),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["recipe_id"], ["meal_recipes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("meal_leftovers", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_leftovers_recipe_id"), ["recipe_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_leftovers_workspace_id"), ["workspace_id"], unique=False)

    with op.batch_alter_table("meal_plan_entries", schema=None) as batch_op:
        batch_op.add_column(sa.Column("serve_time", sa.String(length=5), nullable=True))
        batch_op.add_column(sa.Column("fueling", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("is_leftover", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("leftover_id", sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f("ix_meal_plan_entries_leftover_id"), ["leftover_id"], unique=False)
        batch_op.create_foreign_key("fk_meal_plan_entries_leftover_id", "meal_leftovers",
                                    ["leftover_id"], ["id"], ondelete="SET NULL")

    with op.batch_alter_table("meal_plans", schema=None) as batch_op:
        batch_op.add_column(sa.Column("prep_notes", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("budget", sa.Float(), nullable=True))

    op.create_table(
        "meal_food_prices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("food_id", sa.Integer(), nullable=False),
        sa.Column("store_name", sa.String(length=80), nullable=True),
        sa.Column("package_grams", sa.Float(), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("purchased_on", sa.Date(), nullable=True),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["food_id"], ["meal_foods.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("meal_food_prices", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_food_prices_food_id"), ["food_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_food_prices_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "meal_staple_lists",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("notes", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("meal_staple_lists", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_staple_lists_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "meal_staple_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("list_id", sa.Integer(), nullable=False),
        sa.Column("food_id", sa.Integer(), nullable=False),
        sa.Column("grams", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["list_id"], ["meal_staple_lists.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["food_id"], ["meal_foods.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("meal_staple_items", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_staple_items_list_id"), ["list_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_staple_items_food_id"), ["food_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_staple_items_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "meal_experiments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("hypothesis", sa.Text(), nullable=True),
        sa.Column("variables", sa.String(length=300), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("promoted_recipe_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["recipe_id"], ["meal_recipes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["promoted_recipe_id"], ["meal_recipes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("meal_experiments", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_experiments_recipe_id"), ["recipe_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_experiments_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "meal_experiment_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("experiment_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("hydration", sa.Float(), nullable=True),
        sa.Column("flour_blend", sa.String(length=200), nullable=True),
        sa.Column("temperature_c", sa.Float(), nullable=True),
        sa.Column("ferment_hours", sa.Float(), nullable=True),
        sa.Column("ratio_note", sa.String(length=200), nullable=True),
        sa.Column("observation", sa.Text(), nullable=True),
        sa.Column("rating", sa.Integer(), nullable=True),
        sa.Column("formula_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["experiment_id"], ["meal_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("meal_experiment_runs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_experiment_runs_experiment_id"), ["experiment_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_experiment_runs_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "meal_kitchen_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("serve_at", sa.DateTime(), nullable=False),
        sa.Column("people", sa.Integer(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("meal_kitchen_events", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_kitchen_events_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "meal_event_dishes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=False),
        sa.Column("servings", sa.Integer(), nullable=True),
        sa.Column("serve_offset_minutes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["event_id"], ["meal_kitchen_events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["recipe_id"], ["meal_recipes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("meal_event_dishes", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_meal_event_dishes_event_id"), ["event_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_event_dishes_recipe_id"), ["recipe_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_meal_event_dishes_workspace_id"), ["workspace_id"], unique=False)

    with op.batch_alter_table("meal_shopping_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("package_grams", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("estimated_price", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("store_name", sa.String(length=80), nullable=True))


def downgrade():
    with op.batch_alter_table("meal_shopping_items", schema=None) as batch_op:
        batch_op.drop_column("store_name")
        batch_op.drop_column("estimated_price")
        batch_op.drop_column("package_grams")

    op.drop_table("meal_event_dishes")
    op.drop_table("meal_kitchen_events")
    op.drop_table("meal_experiment_runs")
    op.drop_table("meal_experiments")
    op.drop_table("meal_staple_items")
    op.drop_table("meal_staple_lists")
    op.drop_table("meal_food_prices")

    with op.batch_alter_table("meal_plans", schema=None) as batch_op:
        batch_op.drop_column("budget")
        batch_op.drop_column("prep_notes")

    with op.batch_alter_table("meal_plan_entries", schema=None) as batch_op:
        batch_op.drop_constraint("fk_meal_plan_entries_leftover_id", type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_meal_plan_entries_leftover_id"))
        batch_op.drop_column("leftover_id")
        batch_op.drop_column("is_leftover")
        batch_op.drop_column("fueling")
        batch_op.drop_column("serve_time")

    op.drop_table("meal_leftovers")

    with op.batch_alter_table("meal_pantry_items", schema=None) as batch_op:
        batch_op.drop_column("leftover")
        batch_op.drop_column("expires_on")
        batch_op.drop_column("purchased_on")
        batch_op.drop_column("location")

    op.drop_table("meal_day_kinds")
    op.drop_table("meal_nutrition_targets")
    op.drop_table("meal_substitutions")
    op.drop_table("meal_recipe_notes")
    op.drop_table("meal_recipe_versions")
    op.drop_table("meal_recipe_steps")

    with op.batch_alter_table("meal_recipe_ingredients", schema=None) as batch_op:
        batch_op.drop_constraint("fk_meal_recipe_ingredients_group_id", type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_meal_recipe_ingredients_group_id"))
        batch_op.drop_column("baker_role")
        batch_op.drop_column("group_id")

    op.drop_table("meal_ingredient_groups")

    with op.batch_alter_table("meal_recipes", schema=None) as batch_op:
        batch_op.drop_column("version")
        batch_op.drop_column("rating")
        batch_op.drop_column("notes")
        batch_op.drop_column("equipment")
        batch_op.drop_column("dietary")
        batch_op.drop_column("allergens")
        batch_op.drop_column("source_url")
        batch_op.drop_column("source_name")
        batch_op.drop_column("serving_grams")
        batch_op.drop_column("yield_unit")
        batch_op.drop_column("yield_amount")
        batch_op.drop_column("ferment_minutes")
        batch_op.drop_column("rest_minutes")
        batch_op.drop_column("cook_minutes")
