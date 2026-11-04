# Spec: core CSV import helper (core-import-helper)

- **Requested by:** Danny (lane S8)   **Owner (builder):** Coder bot
- **App:** core, projects, meals
- **Risk tier:** T2   **Date:** 2026-10-24

## Outcome (one sentence, observable)

Every app CSV import goes through one core helper: the same header rules, caps, per-line errors, workspace upsert, dry-run preview, CLI, and template download. Project tasks keep their current behavior. Meals can import recipes.

## Why now

Each app had its own CSV reader. A bad file could be handled differently, and a new importer meant copying the caps and the header logic.

## Scope

- In: `platform_app/core/imports.py` (field list, header normalize, size and row caps, per-line errors, dry-run, template CSV, `flask import`). Projects tasks moved onto it. Meals recipes importer. Lenient numbers through `parse_finite`.
- Out: moving portfolio, real estate, or opportunities importers. New columns. A migration. Login, session, CSRF, or security header changes.

## Allowed paths

- `platform_app/core/imports.py`, `platform_app/core/cli.py`, `platform_app/core/templates/imports/preview.html`
- `platform_app/apps/projects/import_tasks.py`, `csv_import.py`, `views.py`, `templates/projects/home.html`
- `platform_app/apps/meals/import_recipes.py`, `csv_import.py`, `views.py`, `templates/meals/home.html`
- `tests/test_import_helper.py`, `platform_app/apps/meals/tests/test_recipe_import.py`
- `docs/specs/core-import-helper.md`, `CHANGELOG.md`

## Forbidden

- Cross-app imports (`apps/X` must not import `apps/Y`). Live API calls. Migrations. Auth or security header edits.

## Acceptance criteria (testable)

1. Given a header row, when it is read, then names are lowercased and spaces (and other separators) become underscores. An unknown column is ignored. A missing required column is a file error and nothing is written.
2. Given a file over the byte cap or the row cap, when it is imported, then the request is refused with a message and no partial write. A bad UTF-8 file or a cell over 128 KiB returns an error, never HTTP 500.
3. Given the same key in the current workspace, when the file is imported again, then the row is updated and not duplicated. A row in another workspace is left alone (the other workspace's page returns 404).
4. Given Preview on the web form, or `flask import <app> <file> --dry-run`, when the file is valid, then the page or the CLI lists what would be created, updated, and skipped, with per-line errors, and the database is unchanged. Import without dry-run writes.
5. Given `GET` the importer template route, when a viewer is signed in, then the body is one CSV header row built from that importer's fields.
6. Given `flask import <app> <file> [--dry-run] [--workspace <id>]`, when the app has an importer, then it runs against that workspace (the default workspace when the flag is omitted).
7. Given a number field, when the cell is `1,234.50` or `$12`, then `parse_import_number` accepts it via `parse_finite`. A comma inside a CSV cell is quoted, the same as any other comma. `BAD_NUMBERS` (nan, inf, 1e400, and the rest of the list) is refused. `-1` is refused on servings and minutes. Those columns stay whole numbers on the existing integer columns: a fraction such as `1,234.50` is a per-line error, not a migration.

## Test plan

- Unit: header normalize, caps, encoding, huge cell, lenient numbers, `BAD_NUMBERS`, dry-run counts, upsert, other workspace.
- Web: projects and meals upload, preview, template, viewer 403 on POST, other workspace 404.
- CLI: `flask import` with and without `--dry-run` and `--workspace`.
- Existing `platform_app/apps/projects/tests/test_task_import.py` stays unchanged and must pass.

## Rollout

- Feature flag: none. The helper is the import path for tasks and recipes.
- Migration: none. Recipe servings and minutes already exist as integers.

## Open questions

None. Fractional recipe numbers are refused per line because the columns are already integers. Storing a fraction would need a migration, which this lane does not take.

## Permission boundary

The assistant may read the repo, edit the allowed paths, and run local checks. No live network, secrets, or merge.
