# Meal Planner (`meals`)

Plan the week's meals from a recipe library, and later get nutrition totals and a shopping list.
This is the Phase 2 starter shell: workspace-scoped recipes and weekly plan entries with a page,
an API, admin views, seed rows and tests. Nothing is fetched from outside yet.

## What is here

| Piece | Where |
|---|---|
| Home page (signed in, viewer and up) | `/meals/` (this week; `?week=YYYY-MM-DD` picks another), nav entry "Meals" |
| Tables | `meal_recipes` (name, servings, prep_minutes, tags, instructions), `meal_plan_entries` (recipe_id, day, meal, servings, notes) |
| API | `/api/v1/recipes` (scopes `recipes:read`, `recipes:write`), `/api/v1/plan-entries` (scopes `plan_entries:read`, `plan_entries:write`, filter `?recipe_id=`) |
| Admin | `/admin/admin_recipes/`, `/admin/admin_plan_entries/` (menu "Meal Planner") |
| Seed | three `Example ... (fake)` recipes and five plan entries in the current week |
| Migrations | `0014_meal_recipes`, `0015_meal_plan_entries` |

A plan entry's `meal` is one of `dinner` (default), `breakfast`, `lunch`, `snack`. Its recipe must
belong to the same workspace (the API answers 422 otherwise). Deleting a recipe deletes its plan
entries.

## Next steps

1. Phase 2 data connector: USDA FoodData Central (free api.data.gov key, 1,000 requests per hour;
   cache aggressively or load the bulk downloads) into `meal_foods`, `meal_nutrients` and
   `meal_recipe_ingredients` with grams as the canonical unit.
2. Nutrition per serving and weekly totals against targets.
3. Shopping list grouped by store section, and a pantry.
4. A plan helper (AI) that respects calorie and exclusion constraints; optional SourFlour bread
   products via its export.
