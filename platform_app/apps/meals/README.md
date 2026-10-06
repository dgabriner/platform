# Meal Planner (`meals`)

Plan the week's meals from a recipe library. Workspace-scoped recipes and plan entries.

## What is here

| Piece | Where |
|---|---|
| Home page | `/meals/` (week grid + recipes + shopping list) |
| Detail page (P4.5) | `/meals/recipes/<id>` and `/api/v1/recipes/<id>/detail`: fields, ingredients, plan slots, shopping/week links |
| Printable shopping list | `/meals/shopping?week=YYYY-MM-DD` |
| Tables | `meal_recipes` (with `ingredients` text, one per line), `meal_plan_entries` |
| API | `/api/v1/recipes`, `/api/v1/plan-entries` |
| Seed | three fake recipes with ingredients; a plan for the current week |
| Migration | `0014`/`0015`, `0020_p25_first_feat` |

## First feature (P2.5)

Shopping list for the selected week: aggregates ingredients from planned recipes (scales by
plan servings vs recipe servings when both are set). Printable view for the store.

## Recipe detail (P4.5)

Each recipe name on the home page (and planned slots on the week grid) links to
`/meals/recipes/<id>`. The page and `GET /api/v1/recipes/<id>/detail` (viewer, token scope
`recipes:read`) show:

- recipe fields (servings, prep minutes, tags, instructions);
- ingredients parsed from the stored one-per-line text;
- plan entries in this workspace that use the recipe (day, meal, servings), with links back
  to the week grid;
- links to the current week's grid and the printable shopping list.

Another workspace's recipe is 404; its plan entries stay hidden. With the app switched off
both routes are 404. No migration and no change under `platform_app/core/`.

## Next steps

USDA FoodData Central nutrition, pantry, store-section grouping.
