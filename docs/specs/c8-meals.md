# C8 Meal Planner

- **Requested by:** Danny (report Phase 8)   **Owner (builder):** Coder bot
- **App:** meals
- **Risk tier:** T2   **Date:** 2026-10-08

## Outcome
One real week planned and shopped from the app: foods from USDA FoodData Central, recipes with
ingredients in grams and nutrition per serving, a plan helper that fills the week inside a
calorie range without excluded foods, and a shopping list that sums grams across recipes,
subtracts the pantry, groups by store section and is checked off in the store.

## Goal
Make the Meal Planner shell genuinely useful toward report section 8 row 8 (FDC loader, recipes,
weekly plan, shopping list, AI plan helper) and section 7.4 (foods, nutrients, recipe
ingredients, pantry, plans, shopping lists; unit conversion to grams, nutrient math, a plan
constraints solver). Everything lives in `apps/meals` plus one additive migration and the head
test. No change under `platform_app/core/`.

## Acceptance
1. Tables, all `meal_` prefixed and workspace-scoped: `meal_foods` (FDC id unique per workspace,
   description, data type, category, store section, FDC portions as `[{label, amount, grams}]`,
   source, publication date), `meal_nutrients` (per 100 g, tracked nutrients only),
   `meal_recipe_ingredients` (food and grams, plus the quantity and unit as entered),
   `meal_pantry_items` (grams at home, one row per food), `meal_plans` (week targets: kcal range,
   people, exclusions, meals), `meal_shopping_lists` and `meal_shopping_items` (saved list with
   needed, pantry and buy grams and a check per item). Additive migration
   `0031_meal_c8_foods_plan_shop` after `0030_re_watch_changes`, single head
   (`tests/test_migration_0024.py`, a labeled `test-change`), up/down/up on SQLite with inserts
   into every new table and an FK check (`tests/test_migration_0031.py`).
2. FDC loader (`fdc.py`): reads one food, a list, a bulk download file (`SRLegacyFoods`,
   `FoundationFoods`, `SurveyFoods`, `BrandedFoods`) or saved search results. Energy is 208
   (kcal), falling back to the Atwater values 958 and 957. Caps of 2 MiB and 200 foods per file
   (HTTP 400 on the API, a flash on the page), UTF-8 only, line errors reported. Re-import updates
   in place by FDC id. Rounded search results never replace nutrients or portions loaded from a
   full record, and a store section someone set is kept.
3. Grams are canonical (`units.py`): g, kg, mg, oz, lb convert directly; cups, spoons, ml and l
   use the food's own FDC portion for that unit or its density from another volume portion;
   counts (medium, large, slice, clove, ...) use the matching FDC portion, preferring an exact
   label, then a medium or regular one ("slice, regular" over "slice, snack-size"). When no portion fits,
   the user is asked for grams (no guessing). Pages show grams with pounds or ounces beside them.
4. Nutrition (`nutrition.py`): an ingredient's nutrient is grams / 100 x the FDC amount per
   100 g, a recipe is the sum, per serving divides by servings. A nutrient FDC does not list is
   unknown, not zero, and is named on the page. **Report test (a):** totals match FDC values for
   the test recipes, recomputed in the test straight from the checked-in fixture JSON and
   hand-checked in `fixtures/fdc/README.md` (lentil soup 1447.755 kcal, 361.94 per serving;
   overnight oats 698.63 kcal; toast 265.01 kcal). No live call.
5. Live FDC connector (`fdc_live.py`): a core `Connector` on the core `HttpClient` (cache for a
   day, 1000 calls a day, rate limit, 1 MiB body cap, redirects refused outside
   `api.nal.usda.gov`, key redacted from errors). Off unless `MEALS_FDC_LIVE=1` and `FDC_API_KEY`
   are set; in tests it only reads app config and network is refused. Page form and
   `POST /api/v1/foods/lookup` (409 while off, 404, 502). Tested with a fake transport, including
   the redirect refusal end to end.
6. Plan helper (`planner.py`): deterministic, the same recipes and targets give the same plan.
   It fills the empty slots of the chosen meals (breakfast, lunch, dinner, snack) so that every
   day lands inside the kcal range per person, counting meals already planned, with 1 to 4
   portions per meal, preferring normal portions and variety. Recipes without complete
   nutrition, and recipes whose name, tags, text ingredients, foods or ingredient notes contain an
   exclusion word, are skipped and listed with the reason. A plan is written only when every day
   fits and it passes its own check. AI seam like the Commodities weekly summary: `plan_week`
   takes an optional `ai_client(payload) -> slots`; its proposal must pass the same check or the
   deterministic plan is used. Nothing calls a model. **Report test (b):** 15 planner tests on
   calorie range, exclusions, people, portions, existing meals, infeasible weeks and the AI seam.
7. Shopping list (`shopping.py`): for each plan entry, ingredient grams x entry servings /
   recipe servings, summed per food across recipes, minus the pantry (never below zero), sorted by
   store section. Recipes without ingredients in grams fall back to the old text lines. The saved
   list is checked off item by item; it shows a stale banner when the plan or pantry changed,
   and a rebuild keeps a check unless the amount to buy grew. **Report test (c)** and the
   acceptance test recompute the list independently from the plan entries.
8. Pages: foods and pantry (`/meals/foods/`: import, live lookup status, search, store section,
   delete for admins when unused, pantry by unit or grams), recipe detail (nutrition per serving
   and per recipe, ingredients in grams with add and remove), week plan (`/meals/plan/`: kcal per
   person per day against the targets, in range or below or above, plan helper with preview and
   apply), shopping list (`/meals/shopping`: grouped by section, save and rebuild, check-off with
   HTMX, covered by pantry, printable), home links and shopping in grams. Viewers read only.
9. API on the core patterns: `/api/v1/foods` (list, get, patch store section, delete admin with
   409 while used, import, lookup), `/api/v1/recipes/<id>/ingredients` (list, add, delete admin),
   `/api/v1/recipes/<id>/nutrition`, `/api/v1/pantry`, `/api/v1/meal-plan` (planned weeks,
   newest first, with entry count, days planned and targets), `/api/v1/meal-plan/week` and
   `/suggest`, `/api/v1/shopping` (get, build, check an item). Scopes `foods:*`, `pantry:*`, `shopping:*`, and
   the existing `recipes:*` and `plan_entries:*`. Read is viewer, write is member. Workspace
   isolated: another workspace's food is 404 or refused as a reference.
10. Admin (`/admin`, category Meal Planner): foods (edit store section and description, no
    create; bulk and single delete refuse a food a recipe uses), nutrients read only, recipe
    ingredients, pantry, week targets, shopping lists and items, all on core `OwnerModelView`.
11. `flask seed` loads the FDC fixture, gives the three example recipes ingredients in grams and
    adds one pantry row; recipe and plan counts are unchanged.
12. **Report acceptance:** `test_c8_acceptance.py` plans and shops one week through the pages: FDC
    upload, eight recipes built with kitchen units, pantry, plan helper (1500 to 1900 kcal, no
    peanut) fills 21 meals with every day in range, the saved list matches an independent sum and
    every item is checked off. Screenshots in `hello-db-status/proof/c8-meals-*.png`.

## Report acceptance mapping (section 8 row 8)
| Report item | Status in C8 |
|---|---|
| FDC loader | Covered: file import (bulk, single, list, search) with caps, and an optional live lookup off by default (items 2, 5). |
| Recipes | Covered: ingredients in grams from FDC foods, nutrition per serving (items 3, 4, 8). |
| Weekly plan | Covered: the existing week grid plus a week page with kcal per day against targets (item 8). |
| Shopping list | Covered: grams summed across recipes, pantry subtracted, grouped by store section, checked off (item 7). |
| AI plan helper | Covered as a deterministic helper with an AI seam; no model is called (item 6). A model-backed proposer is a gap. |
| One real week planned and shopped from the app | Covered by the acceptance test and the screenshots (item 12). Danny doing his own week is the real check. |
| Nutrition totals match FDC values for test recipes | Covered (item 4). |
| Plan helper respects calorie and exclusion constraints in tests | Covered (item 6). |

## Gaps against the report (not built here)
- Model-backed plan generation and recipe import from text or a URL (AI, cost and untrusted
  input; the seam is there).
- SourFlour bread products and formulas via export.
- Shopping reminders through notifications (N).
- Drag and drop on the week grid (HTMX forms only).
- Targets beyond calories (protein, sodium); the page shows the nutrients, the helper plans kcal only.

## Out of scope
Any paid or live call in tests, manual food entry without an FDC record, branded food search UI,
cost per item, multi-store lists, cross-app imports.

## Data and sources
| Source | Endpoint or file | Limits and budget | License note |
|---|---|---|---|
| USDA FoodData Central (file) | `fixtures/fdc/*.json`, user uploads of FDC downloads | 2 MiB and 200 foods per file | Public domain (CC0) |
| USDA FoodData Central (live) | `https://api.nal.usda.gov/fdc/v1/food/<id>` | off by default; 1000 calls a day, cached a day, 1 MiB body | Public domain (CC0); key in `FDC_API_KEY` |

## Decisions for Danny
- Only the seven tracked nutrients are stored (energy, protein, fat, carbohydrate, fiber, sugars,
  sodium). Say if you want more (for example saturated fat or potassium).
- Store sections come from the FDC food category (produce, meat, dairy, bakery, pantry, frozen,
  other) and can be changed per food. Say if your store has a different layout.
- The plan helper treats untagged recipes as lunch or dinner. Tag recipes "breakfast" or "snack"
  for those slots.
- Should the live FDC lookup be turned on (needs a free api.data.gov key in `FDC_API_KEY` and
  `MEALS_FDC_LIVE=1`)? It stays off until you say so.

## Known Lows (parked)
- FDC search results carry rounded values (lentil protein 24.6 vs 24.63); they are used only for
  foods not loaded from a full record.
- Only tracked nutrients are stored, so adding one later needs a re-import.
- The FDC connector is not registered as a series source, so it does not show on the /admin
  Connectors page (status is on the foods page).
- Bulk FDC downloads over 2 MiB or 200 foods must be split before upload.
- No manual foods: every food needs an FDC record.
- Exclusion words match substrings ("ham" also matches "graham").
- "each" means the food's medium portion; a food without one needs another unit or grams.
- Count units pick one FDC portion: an exact label, then one that says medium or regular, then the
  first that starts with the unit. Foods with several sizes and neither word (for example "slice,
  thin" and "slice, snack-size" only) use the first; enter grams when it matters.
- Deleting an ingredient through the API needs admin (core API delete rule); the page lets members do it.
- FDC portion sizes can surprise (one "slice" of French bread is 139 g in SR Legacy). The recipe
  page shows the grams each unit became; enter grams when the FDC portion does not fit.
- Checking off a shopping item does not add it to the pantry.
- `tests/test_migration_0024.py` head moved to 0031 (labeled `test-change`).
- The recipe CSV export does not include ingredients in grams (the export test pins its columns).
- The `/admin` forms for recipe ingredients (grams, quantity), pantry (grams) and week targets
  (kcal_min, kcal_max) leave those Float fields off: Flask-Admin 2.2 has no form converter for
  SQLAlchemy 2.1 `Float` (the core Low parked in the C7 spec). So a recipe ingredient or pantry
  row cannot be created in `/admin` (grams is required) and week targets edit there without the
  calorie range. Use the pages or the API. The fix belongs with that core Low (`FloatField`
  overrides plus the same checks as the pages).

## Permission boundary
Read, plan, edit files under `platform_app/apps/meals`, the 0031 migration and its tests, the
head test, this spec; run local checks. No network beyond recording the public FDC fixtures with
DEMO_KEY (no key stored), no push, merge, deploy or outside send.

## Verification evidence
See the final report: focused meals tests, `STRICT=1 make check` on SQLite and Postgres
(`hello-db-status/proof/c8-meals-strict-{sqlite,pg}.log`), screenshots.
