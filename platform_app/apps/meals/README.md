# Meal Planner (`meals`)

Plan the week's meals from a recipe library. Workspace-scoped recipes and plan entries.

## What is here

| Piece | Where |
|---|---|
| Home page | `/meals/` (week grid + recipes + shopping list) |
| Printable shopping list | `/meals/shopping?week=YYYY-MM-DD` |
| Tables | `meal_recipes` (with `ingredients` text, one per line), `meal_plan_entries` |
| API | `/api/v1/recipes`, `/api/v1/plan-entries` |
| Seed | three fake recipes with ingredients; a plan for the current week |
| Migration | `0014`/`0015`, `0020_p25_first_feat` |

## First feature (P2.5)

Shopping list for the selected week: aggregates ingredients from planned recipes (scales by
plan servings vs recipe servings when both are set). Printable view for the store.

## Next steps

USDA FoodData Central nutrition, pantry, store-section grouping.
