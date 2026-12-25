# Meal Planner (`meals`)

Plan the week's meals from a recipe library. Workspace-scoped recipes and plan entries, and
(C8) foods and nutrients from USDA FoodData Central, ingredients in grams, a pantry, a plan helper
and a shopping list you check off. Spec: `docs/specs/c8-meals.md`.

## What is here

| Piece | Where |
|---|---|
| Home page | `/meals/` (week grid + recipes + shopping list in grams, links to the C8 pages; the week stacks on a narrow screen) |
| Detail page (P4.5) | `/meals/recipes/<id>` and `/api/v1/recipes/<id>/detail`: fields, ingredients, plan slots, shopping/week links |
| Shopping list (C8) | `/meals/shopping?week=YYYY-MM-DD`: grouped by store section, save, check off, printable |
| Foods and pantry (C8) | `/meals/foods/`: FDC import, live lookup status, store sections, pantry |
| Week plan (C8) | `/meals/plan/?week=YYYY-MM-DD`: kcal per person per day vs targets, plan helper |
| Tables | `meal_recipes` (with `ingredients` text, one per line), `meal_plan_entries`; C8: `meal_foods`, `meal_nutrients`, `meal_recipe_ingredients`, `meal_pantry_items`, `meal_plans`, `meal_shopping_lists`, `meal_shopping_items` |
| API | `/api/v1/recipes`, `/api/v1/plan-entries`; C8: `/api/v1/foods`, `/api/v1/recipes/<id>/ingredients`, `/api/v1/recipes/<id>/nutrition`, `/api/v1/pantry`, `/api/v1/meal-plan`, `/api/v1/shopping` |
| Admin | `/admin`, category Meal Planner (C8 tables; foods used by a recipe cannot be deleted) |
| Seed | three fake recipes with ingredients (and, C8, ingredients in grams from the FDC fixture); a plan for the current week; one pantry row |
| Migration | `0014`/`0015`, `0020_p25_first_feat`, `0031_meal_c8_foods_plan_shop` |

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

## C8: foods, nutrition, plan helper, shopping (report Phase 8)

How a week goes:

1. **Foods.** On `/meals/foods/` upload FoodData Central JSON (an SR Legacy or Foundation bulk
   download split under 2 MiB and 200 foods, a single food, or saved search results). The
   checked-in sample is `fixtures/fdc/sr_legacy_foods.json` (33 foods). Nutrients are stored per
   100 g for energy, protein, fat, carbohydrate, fiber, sugars and sodium. Each food gets a store
   section from its FDC category; change it on the page.
2. **Recipes.** On a recipe page add ingredients by food with a quantity and a unit (cup, tbsp,
   medium, slice, oz, ...) or in grams. Units convert to grams with the food's FDC portions;
   grams are what is stored. The page shows nutrition per serving and for the whole recipe.
3. **Pantry.** Note what is at home on the foods page; the shopping list subtracts it.
4. **Plan.** On `/meals/plan/` set the calorie range per person per day, people, meals to fill
   and words to exclude (for example `peanut, pork`). Preview, then "Fill empty slots". The
   helper is deterministic and writes the plan only when every day fits. Tag recipes
   `breakfast`, `lunch`, `dinner` or `snack`; untagged ones fit lunch and dinner.
5. **Shop.** On `/meals/shopping` save the list, take it to the store and check items off (also
   printable). If the plan or pantry changes, a banner asks you to rebuild; checks stay unless an
   amount grew.

Modules: `fdc.py` (loader and caps), `units.py` (grams), `nutrition.py`, `planner.py` (helper
and AI seam), `shopping.py`, `edits.py` (writes shared by pages and API), `fdc_live.py`.

### Live FDC lookup (off by default)

Set `MEALS_FDC_LIVE=1` and `FDC_API_KEY` (free from api.data.gov) to fetch single foods by FDC id
from `api.nal.usda.gov`. It runs on the core HTTP client: cached a day, 1000 calls a day, 1 MiB
body cap, redirects to other hosts refused, key redacted. Tests never call it.

### AI seam

`planner.plan_week(..., ai_client=fn)` accepts a proposer that gets a plain data payload
(candidates with kcal per serving, open slots, constraints) and returns slots. Its proposal must
pass the same checks as the deterministic plan or it is rejected. Nothing in the app calls a
model today.

## Kitchen workflows

Recipe pages now keep groups, structured steps, baker's percentages, scaling, versions and cooking
notes. `/meals/recipes/<id>/cook` is the large-type kitchen mode. `/meals/nutrition` shows daily and
weekly nutrients against training, rest and endurance targets; unknown FDC values stay unknown.
`/meals/experiments`, `/meals/events`, `/meals/leftovers` and `/meals/prices` cover the notebook,
event clock, leftovers and manual purchase prices. Spec: `docs/specs/meals-kitchen.md`.

## Next steps

Model-backed plan proposals and recipe import from text (behind the seam), shopping reminders,
SourFlour products, and optional drag and drop on the week grid (every move already has a form).
