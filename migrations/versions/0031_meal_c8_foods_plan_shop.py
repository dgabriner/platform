"""meals C8: foods, nutrients, recipe ingredients, pantry, week targets, shopping lists

Revision ID: 0031_meal_c8_foods_plan_shop
Revises: 0030_re_watch_changes
Create Date: 2026-10-08 11:41:25.636415

Additive only: seven new meal_ tables (foods and nutrients from FoodData Central, recipe
ingredients in grams, pantry, week targets, shopping lists and items). No existing table or row
is changed, so downgrade only drops the new tables.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0031_meal_c8_foods_plan_shop'
down_revision = '0030_re_watch_changes'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('meal_foods',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('fdc_id', sa.Integer(), nullable=True),
    sa.Column('description', sa.String(length=300), nullable=False),
    sa.Column('data_type', sa.String(length=40), nullable=True),
    sa.Column('category', sa.String(length=120), nullable=True),
    sa.Column('store_section', sa.String(length=20), nullable=False),
    sa.Column('portions', sa.JSON(), nullable=True),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('publication_date', sa.String(length=20), nullable=True),
    sa.Column('fetched_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_meal_foods_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_meal_foods')),
    sa.UniqueConstraint('workspace_id', 'fdc_id', name='uq_meal_foods_workspace_id_fdc_id')
    )
    with op.batch_alter_table('meal_foods', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_meal_foods_fdc_id'), ['fdc_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_meal_foods_workspace_id'), ['workspace_id'], unique=False)

    op.create_table('meal_plans',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('week_start', sa.Date(), nullable=False),
    sa.Column('kcal_min', sa.Float(), nullable=True),
    sa.Column('kcal_max', sa.Float(), nullable=True),
    sa.Column('people', sa.Integer(), nullable=False),
    sa.Column('exclusions', sa.String(length=500), nullable=True),
    sa.Column('meals', sa.String(length=100), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_meal_plans_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_meal_plans')),
    sa.UniqueConstraint('workspace_id', 'week_start', name='uq_meal_plans_workspace_id_week_start')
    )
    with op.batch_alter_table('meal_plans', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_meal_plans_workspace_id'), ['workspace_id'], unique=False)

    op.create_table('meal_shopping_lists',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('week_start', sa.Date(), nullable=False),
    sa.Column('built_at', sa.DateTime(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_meal_shopping_lists_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_meal_shopping_lists')),
    sa.UniqueConstraint('workspace_id', 'week_start', name='uq_meal_shopping_lists_workspace_id_week_start')
    )
    with op.batch_alter_table('meal_shopping_lists', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_meal_shopping_lists_workspace_id'), ['workspace_id'], unique=False)

    op.create_table('meal_nutrients',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('food_id', sa.Integer(), nullable=False),
    sa.Column('number', sa.String(length=10), nullable=False),
    sa.Column('fdc_nutrient_id', sa.Integer(), nullable=True),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('unit', sa.String(length=20), nullable=False),
    sa.Column('amount', sa.Float(), nullable=False),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['food_id'], ['meal_foods.id'], name=op.f('fk_meal_nutrients_food_id_meal_foods'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_meal_nutrients_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_meal_nutrients')),
    sa.UniqueConstraint('food_id', 'number', name='uq_meal_nutrients_food_id_number')
    )
    with op.batch_alter_table('meal_nutrients', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_meal_nutrients_food_id'), ['food_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_meal_nutrients_workspace_id'), ['workspace_id'], unique=False)

    op.create_table('meal_pantry_items',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('food_id', sa.Integer(), nullable=False),
    sa.Column('grams', sa.Float(), nullable=False),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['food_id'], ['meal_foods.id'], name=op.f('fk_meal_pantry_items_food_id_meal_foods'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_meal_pantry_items_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_meal_pantry_items')),
    sa.UniqueConstraint('workspace_id', 'food_id', name='uq_meal_pantry_items_workspace_id_food_id')
    )
    with op.batch_alter_table('meal_pantry_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_meal_pantry_items_food_id'), ['food_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_meal_pantry_items_workspace_id'), ['workspace_id'], unique=False)

    op.create_table('meal_recipe_ingredients',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('recipe_id', sa.Integer(), nullable=False),
    sa.Column('food_id', sa.Integer(), nullable=False),
    sa.Column('grams', sa.Float(), nullable=False),
    sa.Column('quantity', sa.Float(), nullable=True),
    sa.Column('unit', sa.String(length=20), nullable=True),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['food_id'], ['meal_foods.id'], name=op.f('fk_meal_recipe_ingredients_food_id_meal_foods')),
    sa.ForeignKeyConstraint(['recipe_id'], ['meal_recipes.id'], name=op.f('fk_meal_recipe_ingredients_recipe_id_meal_recipes'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_meal_recipe_ingredients_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_meal_recipe_ingredients'))
    )
    with op.batch_alter_table('meal_recipe_ingredients', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_meal_recipe_ingredients_food_id'), ['food_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_meal_recipe_ingredients_recipe_id'), ['recipe_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_meal_recipe_ingredients_workspace_id'), ['workspace_id'], unique=False)

    op.create_table('meal_shopping_items',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('list_id', sa.Integer(), nullable=False),
    sa.Column('food_id', sa.Integer(), nullable=True),
    sa.Column('name', sa.String(length=300), nullable=False),
    sa.Column('store_section', sa.String(length=20), nullable=False),
    sa.Column('needed_grams', sa.Float(), nullable=False),
    sa.Column('pantry_grams', sa.Float(), nullable=False),
    sa.Column('buy_grams', sa.Float(), nullable=False),
    sa.Column('checked', sa.Boolean(), nullable=False),
    sa.Column('checked_at', sa.DateTime(), nullable=True),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['food_id'], ['meal_foods.id'], name=op.f('fk_meal_shopping_items_food_id_meal_foods'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['list_id'], ['meal_shopping_lists.id'], name=op.f('fk_meal_shopping_items_list_id_meal_shopping_lists'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_meal_shopping_items_workspace_id_workspaces')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_meal_shopping_items'))
    )
    with op.batch_alter_table('meal_shopping_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_meal_shopping_items_food_id'), ['food_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_meal_shopping_items_list_id'), ['list_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_meal_shopping_items_workspace_id'), ['workspace_id'], unique=False)



def downgrade():
    with op.batch_alter_table('meal_shopping_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_meal_shopping_items_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_meal_shopping_items_list_id'))
        batch_op.drop_index(batch_op.f('ix_meal_shopping_items_food_id'))

    op.drop_table('meal_shopping_items')
    with op.batch_alter_table('meal_recipe_ingredients', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_meal_recipe_ingredients_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_meal_recipe_ingredients_recipe_id'))
        batch_op.drop_index(batch_op.f('ix_meal_recipe_ingredients_food_id'))

    op.drop_table('meal_recipe_ingredients')
    with op.batch_alter_table('meal_pantry_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_meal_pantry_items_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_meal_pantry_items_food_id'))

    op.drop_table('meal_pantry_items')
    with op.batch_alter_table('meal_nutrients', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_meal_nutrients_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_meal_nutrients_food_id'))

    op.drop_table('meal_nutrients')
    with op.batch_alter_table('meal_shopping_lists', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_meal_shopping_lists_workspace_id'))

    op.drop_table('meal_shopping_lists')
    with op.batch_alter_table('meal_plans', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_meal_plans_workspace_id'))

    op.drop_table('meal_plans')
    with op.batch_alter_table('meal_foods', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_meal_foods_workspace_id'))
        batch_op.drop_index(batch_op.f('ix_meal_foods_fdc_id'))

    op.drop_table('meal_foods')
