# Spec: meals kitchen, nutrition and cooking workflows

- **Requested by:** Danny (culinary kitchen request)   **Owner (builder):** Cloud Agent
- **App:** meals
- **Risk tier:** T2   **Date:** 2026-12-23

## Outcome (one sentence, observable)

An advanced home cook can keep versioned recipes with baker's percentages, cook from a large-type kitchen mode, shop from a mobile check-off list, plan training and rest days against nutrition targets that leave unknown nutrients unknown, and record experiments that can be promoted into recipes.

## Why now

C8 delivered FDC foods, grams, a calorie plan helper and a shopping list. The library is still a calorie-oriented week grid. Everyday cooking, sourdough, endurance fueling and multiday holiday work need recipe structure, history, pantry locations, costs and a kitchen workflow.

## Scope

- In:
  - Recipe groups, structured steps, prep/cook/rest/ferment times, yield, scaling, baker's percentages, equipment, substitutions, allergens, source, notes, ratings, versions.
  - Nutrition per ingredient, recipe, serving, day and week. Training-day and rest-day targets. Meal timing and fueling slots. Completeness that treats missing FDC values as unknown.
  - Week calendar with copy-week, move-slot (accessible alternative to drag), leftovers, meal-prep notes.
  - Explainable planner that can write a partial plan and list unmet constraints.
  - Pantry location, purchase and expiry dates, leftover lots.
  - Shopping: package size, estimated price, staples, pantry deduction, mobile check-off, recipe cost from manual prices.
  - Cooking mode with scaled quantities, checklist, step navigation and timers.
  - Event schedule that walks dish steps backward from a serve time.
  - Experiment notebook and promote-to-recipe.
  - Seed demonstrations for everyday meals, sourdough, endurance days and holiday cooking.
- Out (non-goals):
  - Medical or diagnostic claims.
  - Live FDC or Commodities price imports.
  - Cross-app imports.
  - Open sign-up, outbound messages, drag-only interactions with no form fallback.
  - Treating a missing nutrient as zero.

## Allowed paths

- `platform_app/apps/meals/**`
- `migrations/versions/0040_meal_kitchen.py`
- `tests/test_migration_0040.py`
- `tests/test_migration_0024.py` (head id only, `test-change`)
- `docs/specs/meals-kitchen.md`
- `docs/migrations-reserved.md`
- `platform_app/apps/meals/README.md`
- `platform_app/core/static/js/ui.js` (cooking-mode timer only; app pages cannot use inline scripts)

## Forbidden

- Cross-app imports, live API calls in tests, hard-coded personal preferences, hotspot files without approval
- Dropping or renaming existing columns
- Weakening existing nutrition totals tests

## Data and sources

| Source | Endpoint or file | Limits and budget | License note |
|---|---|---|---|
| USDA FoodData Central (file) | `fixtures/fdc/sr_legacy_foods.json`, `fixtures/fdc/kitchen_staples.json` | existing 2 MiB / 200 food caps | Public domain (CC0) |
| Manual purchase prices | user entry | no network | n/a |

## Acceptance criteria (testable)

1. Given a recipe with flour, water and salt in grams, when baker's percentages are computed, then flour is 100 and hydration is water grams / flour grams.
2. Given a recipe for 2 servings, when cooking mode or the recipe page is opened with `servings=4`, then ingredient grams double.
3. Given an ingredient change, when the recipe is saved, then the previous snapshot is stored as a version and can be compared with the current formula.
4. Given a food with no FDC fiber value, when day or recipe nutrition is shown, then fiber is unknown or partial, never silently zero.
5. Given training-day and rest-day targets, when the week page is opened, then each day uses the matching target set.
6. Given a saved shopping list, when viewed at a narrow width, then each item has a check-off control of at least 44 px and pantry grams stay subtracted.
7. Given a recipe with structured steps, when cooking mode is opened, then the current step, ingredient checklist and scaled amounts are shown.
8. Given an event with a serve time and a braise plus overnight rest, when the schedule is built, then earlier steps start before later ones and the last step ends at serve time.
9. Given a successful experiment, when it is promoted, then a recipe version is written and the experiment stays linked.
10. Given `flask seed` on an empty workspace, when the meals home and kitchen pages load, then everyday, sourdough, endurance and holiday demonstration rows are present and labeled fake/example.
11. Viewers can read kitchen pages. Members can write. Another workspace's recipe, experiment or event is 404.
12. Migration `0040_meal_kitchen` is additive, has a downgrade, and `flask db check` stays clean.

## Test plan

- Unit: baker's math, scaling, unknown nutrients, event schedule, planner explanations, recipe cost.
- API/pages: cooking mode, versions, shopping check-off, experiments, workspace isolation, roles.
- Migration: up/down/up on SQLite with child rows.

## Rollout

- Feature flag: none (same meals app, additive).
- Migration plan: expand only. Existing recipe, pantry and plan rows keep working. New columns are nullable or have defaults.

## Open questions (must be empty or answered before build)

- Answered: keep C8 calorie helper behavior; add a separate partial-fill path.
- Answered: no Commodities import; costs come from manual `meal_food_prices`.
- Answered: drag and drop is optional; every move has a form.

## Permission boundary

The assistant may:
- [x] Read repository files
- [x] Propose a plan
- [x] Edit named files (list under Allowed paths)
- [x] Run local checks (`make check`, focused pytest, ruff)
- [x] Install dependencies (normally unchecked)
- [ ] Use network access (normally unchecked)
- [ ] Touch secrets, production data, deploy, push, or external sends (normally unchecked)

Network was used only to record public FDC fixture JSON for water, salt, yeast and honey. Tests never call the network.

## Verification evidence

- Baseline command and result (`make check` or `STRICT=1 make check`):
- Focused test command and result:
- Lint / type / migrations / secrets:
- Manual / user-path check:

## AI contract pointer

For the fuller AI change-contract template (team corpus, not in this repo) see `/workspace/ai-development-upgrade/11-templates/change-contract.md`.
