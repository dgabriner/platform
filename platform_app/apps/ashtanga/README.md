# Ashtanga (ashtanga app)

Series, ordered sequences and an asana library with Sanskrit and English names, at `/ashtanga/`. Spec: `docs/specs/ash1-ashtanga-module.md`. The content is a draft transcribed from workbooks and is marked as such on every page.

## Pages

- `/ashtanga/` home: series cards, search, the draft notice
- `/ashtanga/series/<slug>` a series with its sections and numbered pose tiles
- `/ashtanga/series/<slug>/<section>` the guided, ordered walk through one section
- `/ashtanga/poses` the Asana Library (`?q=` name, `?series=`), live search with HTMX
- `/ashtanga/poses/<slug>` one pose and every step that uses it
- `/ashtanga/assets/<key>.svg` an illustration, access checked
- `/ashtanga/about` what the content is and is not

## Data

Five `ash_` tables (migration `0048_ash_ashtanga`): `ash_series`, `ash_sections`, `ash_poses`, `ash_assets`, `ash_positions`. They are shared reference content and have no `workspace_id` on purpose. Personal data (journal, custom sequences, progress) will be separate workspace scoped tables. See `models/content.py`.

Content lives in `data/ashtanga_seed_v1.json` and `assets/svg/` (148 SVGs, each with a SHA-256 in the JSON).

```
flask ashtanga check            # validate the seed and illustrations, write nothing
flask ashtanga load             # insert missing rows; safe to repeat
flask ashtanga load --refresh   # also rewrite rows still marked draft; reviewed rows are kept
flask ashtanga stats            # row counts and review status
flask starter-data --apps ashtanga   # the same load, through the platform's real content command
```

On a host with no shell, the platform owner can press Load the draft content on the empty `/ashtanga/` page (same insert only load).

To add a series, add rows to a seed file (series, sections, positions, and any new poses or assets) and run `load`. Existing rows are never overwritten by a plain load. To correct a row, edit it in the admin (Ashtanga menu) and set its review status past `draft` so a refresh leaves it alone.

## Access

Reference pages need a signed-in user (any role, no workspace needed). `ASHTANGA_PUBLIC=1` opens them to anonymous readers. Pages always carry `noindex`. Use `access.reference_access` for reference pages and `access.private_access` (signed in plus a current workspace) for anything personal.

## Tests

`platform_app/apps/ashtanga/tests/` (content, loader, views, admin, CLI) and `tests/test_migration_0048.py`.
